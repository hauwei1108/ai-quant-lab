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
	return map[string]any{"status": "passed", "execution_scope": "isolated_selection_and_acceptance", "trading_date": proposal.TradingDate, "strategy_id": proposal.StrategyID, "strategy_version": proposal.StrategyVersion, "original_input_sha256": originalSHA, "proposal_sha256": hex.EncodeToString(proposalHash[:]), "receipt": receipt, "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "simulation": true, "live_effect": "none"}, nil
}

// rehearseActiveDailySelection validates the freshly produced selector output
// through the same proposal, deterministic Regime, Strategy and receiving
// gates in a no-network, no-secret, no-Broker candidate container.
func rehearseActiveDailySelection(ctx context.Context, root, db, contextPath, inputPath, proposalPath string) (map[string]any, error) {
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
	if err != nil || proposal.Phase != agentpaper.PhasePremarket || proposal.FallbackReason != "" || proposal.Action != "select" {
		return nil, fmt.Errorf("fresh selected premarket proposal is required")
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
	observation := paperday.ObserveRegimeShadow(ctx, root, input.TradingDate, proposal.Regime, nil)
	if !observation.ValidatesActiveSelector() {
		return nil, fmt.Errorf("fresh selector proposal differs from deterministic v2.1 Regime")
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
	if !eligible {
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
	proposalHash := sha256.Sum256(proposalRaw)
	return map[string]any{"status": "passed", "execution_scope": "isolated_active_selection_and_acceptance", "selector_version": "2.0.0", "regime_spec_version": "2.1.0", "active_regime_verified": true, "strategy_eligibility_verified": true, "decision_action": decision.Action, "proposal_sha256": hex.EncodeToString(proposalHash[:]), "receipt": receipt, "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "simulation": true, "live_effect": "none"}, nil
}
