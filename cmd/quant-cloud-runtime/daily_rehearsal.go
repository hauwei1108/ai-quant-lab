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
