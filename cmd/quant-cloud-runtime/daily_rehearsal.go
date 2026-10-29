package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// Replay only selection -> actual Strategy Tool -> the real receiving gate.
// Canonical SQLite is read-only. No Broker, Risk, order or live capability is used.
func rehearseDailySelection(ctx context.Context, root, db, contextPath, proposalPath string) (map[string]any, error) {
	if os.Getenv("AIQL_DAILY_REHEARSAL_ISOLATED") != "1" {
		return nil, fmt.Errorf("isolated candidate is required")
	}
	if _, err := os.Stat("/run/aiql-broker/broker.sock"); !os.IsNotExist(err) {
		return nil, fmt.Errorf("rehearsal must not have Broker access")
	}
	for _, key := range []string{"OPENAI_API_KEY", "FINMIND_TOKEN", "SHIOAJI_API_KEY", "SHIOAJI_SECRET_KEY", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"} {
		if os.Getenv(key) != "" {
			return nil, fmt.Errorf("rehearsal must not have credentials")
		}
	}
	proposal, proposalRaw, err := agentpaper.LoadDailyProposal(proposalPath)
	if err != nil || proposal.Phase != agentpaper.PhasePremarket || proposal.Action != "select" || proposal.FallbackReason != "" {
		return nil, fmt.Errorf("original selected proposal is required")
	}
	store, err := opsruntime.OpenReadOnly(ctx, db)
	if err != nil {
		return nil, err
	}
	defer store.Close()
	original, found, err := store.AcceptedDailyDecision(ctx, proposal.TradingDate, proposal.Phase)
	if err != nil || !found {
		return nil, fmt.Errorf("canonical original input is unavailable: %v", err)
	}
	var input agentpaper.InputSnapshot
	if json.Unmarshal(original.InputBytes, &input) != nil || input.SchemaVersion != 3 || !input.Position.Verified || input.Position.Contracts != 0 {
		return nil, fmt.Errorf("verified original flat snapshot is required")
	}
	originalHash := sha256.Sum256(original.InputBytes)
	originalSHA := hex.EncodeToString(originalHash[:])
	if err = proposal.Validate(input, originalSHA); err != nil {
		return nil, fmt.Errorf("proposal does not match original input: %w", err)
	}
	replayAt := input.IssuedAt.Add(time.Minute)
	clock := func() time.Time { return replayAt }
	image := os.Getenv("AIQL_IMAGE_DIGEST")
	execution, contextSHA, err := agentpaper.LoadExecutionContext(contextPath, root, image, replayAt)
	if err != nil || !execution.IsDailySelection() {
		return nil, fmt.Errorf("candidate daily Context is invalid")
	}
	profiles := execution.DailyStrategies()
	if len(profiles) != len(input.Candidates) {
		return nil, fmt.Errorf("candidate roster differs from original day")
	}
	for index, profile := range profiles {
		originalProfile := input.Candidates[index].DailyStrategy
		if profile.Strategy != originalProfile.Strategy || profile.SignalConfig != originalProfile.SignalConfig || profile.MaximumPlannedLossTWD != originalProfile.MaximumPlannedLossTWD || profile.RoundTripCostsTWD != originalProfile.RoundTripCostsTWD {
			return nil, fmt.Errorf("frozen strategy differs from original day")
		}
		input.Candidates[index].DailyStrategy = profile
	}
	strategyEligible := false
	for _, profile := range profiles {
		if profile.Strategy.ID == proposal.StrategyID && profile.Strategy.Version == proposal.StrategyVersion && store.VerifyDailyStrategyEligibility(ctx, root, profile, proposal.TradingDate) == nil {
			strategyEligible = true
		}
	}
	if !strategyEligible {
		return nil, fmt.Errorf("selected strategy lacks canonical eligibility")
	}
	// Rebind executable/control identity only in the isolated copy. Dates,
	// evidence fingerprints, position and the AI selection stay original.
	input.ExactImageDigest, input.OperationalReleaseID, input.TaskContextSHA256 = image, execution.ReleaseID(), contextSHA
	inputRaw, err := json.Marshal(input)
	if err != nil {
		return nil, err
	}
	inputHash := sha256.Sum256(inputRaw)
	inputSHA := hex.EncodeToString(inputHash[:])
	proposal.InputSHA256 = inputSHA
	selector, err := paperday.NewDailySelection(root, clock)
	if err != nil {
		return nil, err
	}
	decision, err := selector.Build(ctx, execution, contextSHA, input, inputSHA, proposal, nil)
	if err != nil {
		return nil, fmt.Errorf("real Strategy evaluation failed: %w", err)
	}
	profile, err := paperday.LoadExecutionProfile(root, execution)
	if err != nil {
		return nil, err
	}
	handoff, err := paperday.NewHandoff(profile.Plan(), execution, contextSHA, root, image, clock)
	if err != nil {
		return nil, err
	}
	directory, err := os.MkdirTemp("", "daily-acceptance-")
	if err != nil {
		return nil, err
	}
	defer os.RemoveAll(directory)
	inputPath, decisionPath := filepath.Join(directory, "input.json"), filepath.Join(directory, "decision.json")
	decisionRaw, err := json.Marshal(decision)
	if err != nil {
		return nil, err
	}
	if err = os.WriteFile(inputPath, inputRaw, 0o600); err != nil {
		return nil, err
	}
	if err = os.WriteFile(decisionPath, decisionRaw, 0o600); err != nil {
		return nil, err
	}
	receipt, err := handoff.Accept(inputPath, decisionPath, contextPath, "")
	if err != nil {
		return nil, fmt.Errorf("real receiving gate failed: %w", err)
	}
	proposalHash := sha256.Sum256(proposalRaw)
	return map[string]any{"status": "passed", "execution_scope": "isolated_selection_and_acceptance", "trading_date": proposal.TradingDate, "strategy_id": proposal.StrategyID, "strategy_version": proposal.StrategyVersion, "decision_action": decision.Action, "strategy_eligibility_verified": true, "original_input_sha256": originalSHA, "proposal_sha256": hex.EncodeToString(proposalHash[:]), "receipt": receipt, "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "simulation": true, "live_effect": "none"}, nil
}

// rehearseOffsessionDailySelection replays one canonical accepted Paper proposal
// through the candidate image while markets are closed. It has no Broker,
// credentials, network, Risk or order capability and never writes canonical rows.
func rehearseOffsessionDailySelection(ctx context.Context, root, db, contextPath, tradingDate string) (map[string]any, error) {
	if os.Getenv("AIQL_DAILY_REHEARSAL_ISOLATED") != "1" {
		return nil, fmt.Errorf("isolated candidate is required")
	}
	if _, err := os.Stat("/run/aiql-broker/broker.sock"); !os.IsNotExist(err) {
		return nil, fmt.Errorf("rehearsal must not have Broker access")
	}
	for _, key := range []string{"OPENAI_API_KEY", "FINMIND_TOKEN", "SHIOAJI_API_KEY", "SHIOAJI_SECRET_KEY", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"} {
		if os.Getenv(key) != "" {
			return nil, fmt.Errorf("rehearsal must not have credentials")
		}
	}
	accepted, replayDate, replayAgeDays, compatible, err := loadLatestOffsessionCanonicalSelection(ctx, db, tradingDate)
	if err != nil {
		return nil, err
	}
	proposalHash := sha256.Sum256(accepted.ProposalBytes)
	if !compatible {
		return map[string]any{"status": "not_observed", "reason": "historical_control_incompatible", "execution_scope": "isolated_selection_and_acceptance", "trading_date": replayDate, "replay_anchor": tradingDate, "replay_age_days": replayAgeDays, "proposal_sha256": hex.EncodeToString(proposalHash[:]), "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}, nil
	}
	directory, err := os.MkdirTemp("", "offsession-selection-")
	if err != nil {
		return nil, err
	}
	defer os.RemoveAll(directory)
	proposalPath := filepath.Join(directory, "proposal.json")
	if err = os.WriteFile(proposalPath, accepted.ProposalBytes, 0o600); err != nil {
		return nil, err
	}
	result, err := rehearseDailySelection(ctx, root, db, contextPath, proposalPath)
	if err != nil {
		return nil, err
	}
	if result["trading_date"] != replayDate {
		return nil, fmt.Errorf("canonical replay trading date changed")
	}
	result["selector_version"] = "2.0.0"
	result["regime_binding_version"] = paperday.RegimeSpecVersion
	result["replay_anchor"] = tradingDate
	result["replay_age_days"] = replayAgeDays
	result["historical_regime_binding_verified"] = true
	result["canonical_shadow_reused"] = false
	result["transaction_authority"] = false
	return result, nil
}

func loadLatestOffsessionCanonicalSelection(ctx context.Context, db, anchorDate string) (opsruntime.AcceptedDailyDecision, string, int, bool, error) {
	anchor, err := time.ParseInLocation(time.DateOnly, anchorDate, paperday.Taipei())
	if err != nil || anchor.Format(time.DateOnly) != anchorDate {
		return opsruntime.AcceptedDailyDecision{}, "", 0, false, fmt.Errorf("canonical replay trading date is invalid")
	}
	store, err := opsruntime.OpenReadOnly(ctx, db)
	if err != nil {
		return opsruntime.AcceptedDailyDecision{}, "", 0, false, err
	}
	defer store.Close()
	for age := 0; age <= 7; age++ {
		candidate := anchor.AddDate(0, 0, -age).Format(time.DateOnly)
		accepted, found, readErr := store.AcceptedDailyDecision(ctx, candidate, agentpaper.PhasePremarket)
		if readErr != nil {
			return opsruntime.AcceptedDailyDecision{}, "", 0, false, readErr
		}
		if !found {
			continue
		}
		var proposal agentpaper.DailyProposal
		if len(accepted.ProposalBytes) == 0 || json.Unmarshal(accepted.ProposalBytes, &proposal) != nil || proposal.SchemaVersion != 1 || proposal.TradingDate != candidate || proposal.Phase != agentpaper.PhasePremarket || proposal.Action != "select" || proposal.FallbackReason != "" {
			continue
		}
		var input agentpaper.InputSnapshot
		inputHash := sha256.Sum256(accepted.InputBytes)
		// Only a proposal the Runtime itself produced under the current Regime
		// specification is replayable; an earlier selector's choice is not.
		compatible := json.Unmarshal(accepted.InputBytes, &input) == nil && input.SchemaVersion == 3 && input.Position.Verified && input.Position.Contracts == 0 && len(proposal.Intents) > 0 && proposal.Regime != nil && proposal.Regime.FinalDecider == paperday.RuntimeRegimeDecider && proposal.Validate(input, hex.EncodeToString(inputHash[:])) == nil
		return accepted, candidate, age, compatible, nil
	}
	return opsruntime.AcceptedDailyDecision{}, "", 0, false, fmt.Errorf("canonical accepted proposal is unavailable")
}

// rehearseActiveDailySelection validates the freshly produced selector output
// through the same proposal, deterministic Regime, Strategy and receiving
// gates in a no-network, no-secret, no-Broker candidate container.
func validActiveRehearsalProposal(proposal agentpaper.DailyProposal) bool {
	if proposal.Phase != agentpaper.PhasePremarket {
		return false
	}
	switch proposal.Action {
	case "select":
		return proposal.FallbackReason == ""
	case "cash":
		return proposal.FallbackReason == "" || agentpaper.ValidFallbackReason(proposal.FallbackReason)
	default:
		return false
	}
}

func rehearseActiveDailySelection(ctx context.Context, root, db, contextPath, inputPath, proposalPath string) (map[string]any, error) {
	return rehearseActiveDailySelectionWithState(ctx, root, db, contextPath, inputPath, proposalPath, "", "")
}

func rehearseActiveDailySelectionWithState(ctx context.Context, root, db, contextPath, inputPath, proposalPath, stateOutput, premarketPath string) (map[string]any, error) {
	if os.Getenv("AIQL_DAILY_REHEARSAL_ISOLATED") != "1" {
		return nil, fmt.Errorf("isolated candidate is required")
	}
	if _, err := os.Stat("/run/aiql-broker/broker.sock"); !os.IsNotExist(err) {
		return nil, fmt.Errorf("rehearsal must not have Broker access")
	}
	for _, key := range []string{"OPENAI_API_KEY", "FINMIND_TOKEN", "SHIOAJI_API_KEY", "SHIOAJI_SECRET_KEY", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"} {
		if os.Getenv(key) != "" {
			return nil, fmt.Errorf("rehearsal must not have credentials")
		}
	}
	proposal, proposalRaw, err := agentpaper.LoadDailyProposal(proposalPath)
	if err == nil && proposal.Phase == agentpaper.PhaseIntraday && stateOutput == "" {
		return rehearseIntradayDailySelection(ctx, root, db, contextPath, inputPath, proposalPath, premarketPath)
	}
	if err != nil || !validActiveRehearsalProposal(proposal) {
		return nil, fmt.Errorf("fresh bounded premarket proposal is required")
	}
	input, _, err := agentpaper.LoadInputSnapshot(inputPath)
	if err != nil || input.SchemaVersion != 3 || input.Phase != agentpaper.PhasePremarket || input.TradingDate != proposal.TradingDate || !input.Position.Verified || input.Position.Contracts != 0 {
		return nil, fmt.Errorf("fresh verified flat selector input is required")
	}
	day, err := time.ParseInLocation(time.DateOnly, input.TradingDate, paperday.Taipei())
	if err != nil {
		return nil, err
	}
	replayAt := day.Add(8*time.Hour + 20*time.Minute)
	clock := func() time.Time { return replayAt }
	execution, contextSHA, err := agentpaper.LoadExecutionContext(contextPath, root, os.Getenv("AIQL_IMAGE_DIGEST"), replayAt)
	if err != nil || !execution.IsDailySelection() {
		return nil, fmt.Errorf("candidate daily Context is invalid")
	}
	input.IssuedAt, input.ExpiresAt, input.Position.AsOf = replayAt.Add(-time.Minute), replayAt.Add(15*time.Minute), replayAt.Add(-time.Minute)
	input.ExactImageDigest, input.OperationalReleaseID, input.TaskContextSHA256 = os.Getenv("AIQL_IMAGE_DIGEST"), execution.ReleaseID(), contextSHA
	inputRaw, err := json.Marshal(input)
	if err != nil {
		return nil, err
	}
	inputHash := sha256.Sum256(inputRaw)
	inputSHA := hex.EncodeToString(inputHash[:])
	proposal.InputSHA256 = inputSHA
	if err = proposal.Validate(input, inputSHA); err != nil {
		return nil, fmt.Errorf("fresh selector proposal is invalid: %w", err)
	}
	regimeVerified := false
	if proposal.Action == "select" {
		observation := paperday.ObserveRegimeShadow(ctx, root, input.TradingDate, proposal.Regime, nil)
		if !observation.ValidatesActiveSelector() {
			return nil, fmt.Errorf("fresh proposal differs from the deterministic v3 Regime")
		}
		regimeVerified = true
	}
	selector, err := paperday.NewDailySelection(root, clock)
	if err != nil {
		return nil, err
	}
	decision, err := selector.Build(ctx, execution, contextSHA, input, inputSHA, proposal, nil)
	if err != nil {
		return nil, fmt.Errorf("fresh selector receiver failed: %w", err)
	}
	store, err := opsruntime.OpenReadOnly(ctx, db)
	if err != nil {
		return nil, err
	}
	defer store.Close()
	eligible := false
	for _, profile := range execution.DailyStrategies() {
		if profile.Strategy.ID == proposal.StrategyID && profile.Strategy.Version == proposal.StrategyVersion && store.VerifyDailyStrategyEligibility(ctx, root, profile, decision.TradingDate) == nil {
			eligible = true
		}
	}
	if proposal.Action == "select" && !eligible {
		return nil, fmt.Errorf("fresh selector strategy lacks canonical eligibility")
	}
	profile, err := paperday.LoadExecutionProfile(root, execution)
	if err != nil {
		return nil, err
	}
	handoff, err := paperday.NewHandoff(profile.Plan(), execution, contextSHA, root, os.Getenv("AIQL_IMAGE_DIGEST"), clock)
	if err != nil {
		return nil, err
	}
	directory, err := os.MkdirTemp("", "active-daily-acceptance-")
	if err != nil {
		return nil, err
	}
	defer os.RemoveAll(directory)
	isolatedInput, isolatedDecision := filepath.Join(directory, "input.json"), filepath.Join(directory, "decision.json")
	decisionRaw, err := json.Marshal(decision)
	if err != nil {
		return nil, err
	}
	if err = os.WriteFile(isolatedInput, inputRaw, 0o600); err != nil {
		return nil, err
	}
	if err = os.WriteFile(isolatedDecision, decisionRaw, 0o600); err != nil {
		return nil, err
	}
	receipt, err := handoff.Accept(isolatedInput, isolatedDecision, contextPath, "")
	if err != nil {
		return nil, fmt.Errorf("fresh selector receiving gate failed: %w", err)
	}
	cashPathVerified := proposal.Action == "cash" && decision.Action == agentpaper.ActionCash && receipt.Action == agentpaper.ActionCash
	if proposal.Action == "cash" && !cashPathVerified {
		return nil, fmt.Errorf("cash rehearsal did not remain cash through the receiver")
	}
	if stateOutput != "" {
		// Mkdir refuses an existing target, including canonical runtime paths.
		// Only the dedicated QA mount is writable in the caller's container.
		if err = os.Mkdir(stateOutput, 0o700); err != nil {
			return nil, err
		}
		isolated, openErr := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: filepath.Join(stateOutput, "runtime.sqlite3")})
		if openErr != nil {
			return nil, openErr
		}
		reboundProposal, marshalErr := json.Marshal(proposal)
		if marshalErr != nil {
			isolated.Close()
			return nil, marshalErr
		}
		err = isolated.RecordDailyRehearsalInput(ctx, store, opsruntime.AcceptedDailyDecision{InputBytes: inputRaw, DecisionBytes: decisionRaw, ProposalBytes: reboundProposal}, replayAt)
		closeErr := isolated.Close()
		if err != nil {
			return nil, err
		}
		if closeErr != nil {
			return nil, closeErr
		}
		if err = os.WriteFile(filepath.Join(stateOutput, "premarket.json"), decisionRaw, 0o600); err != nil {
			return nil, err
		}
	}
	proposalHash := sha256.Sum256(proposalRaw)
	availableCandidates, unavailableCandidates := 0, 0
	for _, candidate := range input.Candidates {
		if candidate.Eligible {
			availableCandidates++
		}
		if candidate.Reason == "market_data_unavailable" {
			unavailableCandidates++
		}
	}
	return map[string]any{"status": "passed", "execution_scope": "isolated_active_selection_and_acceptance", "selector_version": "2.0.0", "regime_spec_version": paperday.RegimeSpecVersion, "proposal_action": proposal.Action, "active_regime_verified": regimeVerified, "strategy_eligibility_verified": eligible, "cash_path_verified": cashPathVerified, "decision_action": decision.Action, "proposal_sha256": hex.EncodeToString(proposalHash[:]), "receipt": receipt, "available_candidate_count": availableCandidates, "data_unavailable_candidate_count": unavailableCandidates, "failed_market_root_count": len(input.FailedMarketRoots), "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "simulation": true, "live_effect": "none"}, nil
}

func rehearseIntradayDailySelection(ctx context.Context, root, db, contextPath, inputPath, proposalPath, premarketPath string) (map[string]any, error) {
	input, inputSHA, err := agentpaper.LoadInputSnapshot(inputPath)
	if err != nil || input.SchemaVersion != 3 || input.Phase != agentpaper.PhaseIntraday {
		return nil, agentpaper.ErrInvalidDecision
	}
	// Capture records IssuedAt before the sequential quote read finishes.
	// Replay after every observation is available, while the normal validators
	// still enforce the input expiry, date and observation freshness bounds.
	replayAt := input.IssuedAt
	for _, observedAt := range []time.Time{input.Position.AsOf, input.IntradayQuote.ObservedAt} {
		if observedAt.After(replayAt) {
			replayAt = observedAt
		}
	}
	clock := func() time.Time { return replayAt.Add(time.Second) }
	execution, contextSHA, err := agentpaper.LoadExecutionContext(contextPath, root, os.Getenv("AIQL_IMAGE_DIGEST"), clock())
	if err != nil || !execution.IsDailySelection() {
		return nil, agentpaper.ErrInvalidDecision
	}
	store, err := opsruntime.OpenReadOnly(ctx, db)
	if err != nil {
		return nil, err
	}
	defer store.Close()
	if _, err = agentpaperexecution.AcceptedPremarketInput(ctx, store, agentpaperexecution.AgentInputConfig{PremarketDecision: premarketPath, RunningImageDigest: os.Getenv("AIQL_IMAGE_DIGEST")}, input.TradingDate, contextSHA); err != nil {
		return nil, err
	}
	premarket, err := agentpaper.LoadDecision(premarketPath)
	if err != nil {
		return nil, err
	}
	proposal, _, err := agentpaper.LoadDailyProposal(proposalPath)
	if err != nil {
		return nil, err
	}
	selector, err := paperday.NewDailySelection(root, clock)
	if err != nil {
		return nil, err
	}
	decision, err := selector.Build(ctx, execution, contextSHA, input, inputSHA, proposal, &premarket)
	if err != nil {
		return nil, err
	}
	directory, err := os.MkdirTemp("", "intraday-acceptance-")
	if err != nil {
		return nil, err
	}
	defer os.RemoveAll(directory)
	decisionPath := filepath.Join(directory, "decision.json")
	raw, err := json.Marshal(decision)
	if err != nil {
		return nil, err
	}
	if err = os.WriteFile(decisionPath, raw, 0o600); err != nil {
		return nil, err
	}
	profile, err := paperday.LoadExecutionProfile(root, execution)
	if err != nil {
		return nil, err
	}
	handoff, err := paperday.NewHandoff(profile.Plan(), execution, contextSHA, root, os.Getenv("AIQL_IMAGE_DIGEST"), clock)
	if err != nil {
		return nil, err
	}
	if _, err = handoff.Accept(inputPath, decisionPath, contextPath, premarketPath); err != nil {
		return nil, err
	}
	return map[string]any{"status": "passed", "execution_scope": "isolated_intraday_selection_and_acceptance", "decision_action": decision.Action, "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "simulation": true, "live_effect": "none"}, nil
}
