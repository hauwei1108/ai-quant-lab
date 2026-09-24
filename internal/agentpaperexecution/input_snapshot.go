package agentpaperexecution

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

type AgentInputConfig struct {
	RepositoryRoot        string
	WorkspaceRoot         string
	TaskContextPath       string
	RunningImageDigest    string
	Phase                 agentpaper.Phase
	PremarketDecision     string
	MarketBundleSHA256    string
	Output                string
	PreserveBrokerContext bool
	Now                   func() time.Time
	OperationLog          operationlog.Recorder
	DBPath                string
	CashOnlyReason        string
}

type inputSnapshotBrokerFactory func(ShioajiBrokerConfig) (*ShioajiBroker, error)

func CaptureAgentPaperInput(ctx context.Context, config AgentInputConfig) (agentpaper.InputSnapshot, string, error) {
	return captureAgentPaperInput(ctx, config, NewShioajiBroker)
}

func captureAgentPaperInput(ctx context.Context, config AgentInputConfig, newBroker inputSnapshotBrokerFactory) (result agentpaper.InputSnapshot, checksum string, err error) {
	if config.Now == nil {
		config.Now = time.Now
	}
	stage := "configuration"
	defer func() {
		if config.OperationLog == nil {
			return
		}
		at := config.Now().In(agentTaipei())
		event := operationlog.Event{Mode: "paper", TradingDate: at.Format(time.DateOnly), CycleID: "agent-paper-" + at.Format("20060102"), Component: "runtime", Stage: "input.capture." + stage, Status: "succeeded", OccurredAt: at}
		if err != nil {
			event.Status, event.ErrorCode = "failed", "input_"+stage+"_failed"
		} else {
			count := 0
			for _, root := range result.MarketRoots {
				count += root.FileCount
			}
			event.Details = map[string]any{"market_file_count": count, "market_root_count": len(result.MarketRoots)}
		}
		config.OperationLog.Record(event)
	}()
	if config.RepositoryRoot == "" || config.WorkspaceRoot == "" || config.TaskContextPath == "" || config.Output == "" || len(config.MarketBundleSHA256) != 64 {
		return agentpaper.InputSnapshot{}, "", ErrInvalidRequest
	}
	now := config.Now().In(agentTaipei())
	stage = "calendar"
	calendar, err := tradingcalendar.Load(filepath.Join(config.RepositoryRoot, "rules", "calendars", "taifex-"+now.Format("2006")+".json"))
	if err != nil {
		return agentpaper.InputSnapshot{}, "", fmt.Errorf("official trading calendar required")
	}
	tradable, err := calendar.IsTradingDate(now)
	if err != nil || !tradable {
		return agentpaper.InputSnapshot{}, "", fmt.Errorf("official trading date required")
	}
	stage = "context"
	contextValue, contextSHA, err := agentpaper.LoadExecutionContext(config.TaskContextPath, config.RepositoryRoot, config.RunningImageDigest, now)
	if err != nil {
		return agentpaper.InputSnapshot{}, "", fmt.Errorf("active Agent Paper context required")
	}
	if contextValue.IsDailySelection() && config.Phase == agentpaper.PhaseIntraday {
		premarket, loadErr := agentpaper.LoadDecision(config.PremarketDecision)
		if loadErr != nil || contextValue.ValidateDecision(config.RepositoryRoot, contextSHA, premarket, premarket.IssuedAt) != nil {
			return agentpaper.InputSnapshot{}, "", agentpaper.ErrInvalidDecision
		}
		contextValue, err = contextValue.ForDecision(premarket)
		if err != nil {
			return agentpaper.InputSnapshot{}, "", err
		}
	}
	cycleID := "agent-paper-" + now.Format("20060102")
	stage = "broker_context"
	readOnly := contextValue.IsDailySelection()
	broker, err := newBroker(ShioajiBrokerConfig{RepositoryRoot: config.RepositoryRoot, WorkspaceRoot: config.WorkspaceRoot, CycleID: cycleID, TaskID: contextValue.TaskID(), Now: config.Now, ReadOnly: readOnly})
	if err != nil {
		return agentpaper.InputSnapshot{}, "", err
	}
	if readOnly || !config.PreserveBrokerContext {
		defer broker.Cleanup()
	}
	stage = "broker_snapshot"
	position, err := broker.SnapshotForNewRisk(ctx, cycleID)
	if err != nil {
		return agentpaper.InputSnapshot{}, "", errors.Join(ErrBrokerStateUnknown, err)
	}
	now = config.Now().In(agentTaipei())
	if !validSnapshot(position, now) || !position.OrdersVerified || position.ActiveOrderCount != 0 || position.UnknownOrderCount != 0 {
		return agentpaper.InputSnapshot{}, "", ErrBrokerStateUnknown
	}
	stage = "market_evidence"
	marketRoots, err := agentInputMarketRoots(config.RepositoryRoot, contextValue.MarketEvidenceRoots())
	if err != nil && !contextValue.IsDailySelection() {
		return agentpaper.InputSnapshot{}, "", err
	}
	cashReason := ""
	if contextValue.IsDailySelection() && (err != nil || config.CashOnlyReason == "market_data_unavailable") && config.Phase == agentpaper.PhasePremarket {
		cashReason = "market_data_unavailable"
		marketRoots = nil
	}
	stage = "strategy_binding"
	var strategy agentpaper.StrategyBinding
	if !contextValue.IsDailySelection() {
		strategy, err = agentInputStrategy(config.RepositoryRoot, contextValue)
		if err != nil {
			return agentpaper.InputSnapshot{}, "", err
		}
	}
	snapshot := agentpaper.InputSnapshot{
		SchemaVersion: 2, TradingDate: now.Format(time.DateOnly), Phase: config.Phase,
		IssuedAt: now, ExpiresAt: now.Add(25 * time.Minute), OperationalReleaseID: contextValue.ReleaseID(),
		ExactImageDigest: config.RunningImageDigest, TaskContextSHA256: contextSHA, Strategy: strategy,
		MarketRoots:        marketRoots,
		MarketBundleSHA256: config.MarketBundleSHA256,
		Position:           agentpaper.PaperPosition{Verified: true, AsOf: position.AsOf, Contracts: position.Position, DailyRealizedPNLTWD: position.DailyRealizedPNLTWD, DailyUnrealizedPNLTWD: position.DailyUnrealizedPNLTWD, IdentifiersRedacted: true},
		NewRiskPermitted:   config.Phase == agentpaper.PhasePremarket && position.Position == 0,
		Simulation:         true, LiveEffect: "none",
	}
	if contextValue.IsDailySelection() {
		if config.DBPath == "" {
			return agentpaper.InputSnapshot{}, "", ErrInvalidRequest
		}
		store, openErr := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: config.DBPath})
		if openErr != nil {
			return agentpaper.InputSnapshot{}, "", openErr
		}
		defer store.Close()
		snapshot.SchemaVersion = 3
		_, snapshot.SelectorSHA256, err = paperday.LoadSelectorConfig(config.RepositoryRoot)
		if err != nil {
			if config.Phase == agentpaper.PhasePremarket && cashReason == "" {
				cashReason = "selector_unavailable"
			}
		}
		snapshot.Selection, err = store.DailySelectionSource(ctx, snapshot.TradingDate)
		if err != nil {
			return agentpaper.InputSnapshot{}, "", err
		}
		eligible := 0
		for _, profile := range contextValue.DailyStrategies() {
			candidate := agentpaper.DailyCandidate{DailyStrategy: profile, Eligible: true}
			if proofErr := store.VerifyDailyStrategyEligibility(ctx, config.RepositoryRoot, profile, snapshot.TradingDate); proofErr != nil {
				if !errors.Is(proofErr, opsruntime.ErrPaperObservationRequired) {
					return agentpaper.InputSnapshot{}, "", proofErr
				}
				candidate.Eligible, candidate.Reason = false, "paper_observation_missing"
			} else if snapshot.Selection.Mode == "ai" || snapshot.Selection.StrategyID == profile.Strategy.ID && snapshot.Selection.StrategyVersion == profile.Strategy.Version {
				eligible++
			}
			snapshot.Candidates = append(snapshot.Candidates, candidate)
		}
		if eligible == 0 && cashReason == "" {
			cashReason = "no_proven_strategy"
			if snapshot.Selection.Mode == "manual" {
				cashReason = "manual_strategy_unavailable"
			}
		}
		if config.Phase == agentpaper.PhasePremarket {
			if snapshot.Selection.IsCash() && cashReason != "market_data_unavailable" {
				cashReason = "manual_cash"
			}
			snapshot.CashOnlyReason = cashReason
			snapshot.NewRiskPermitted = cashReason == "" && position.Position == 0
		}
	}
	if config.Phase == agentpaper.PhaseIntraday {
		stage = "intraday_quote"
		snapshot.ExpiresAt = now.Add(10 * time.Minute)
		snapshot.IntradayQuote, err = broker.IntradayQuote(ctx)
		if err != nil {
			return agentpaper.InputSnapshot{}, "", err
		}
		stage = "premarket_binding"
		premarket, loadErr := agentpaper.LoadDecision(config.PremarketDecision)
		if loadErr != nil || premarket.Phase != agentpaper.PhasePremarket || premarket.TradingDate != snapshot.TradingDate || contextValue.ValidateDecision(config.RepositoryRoot, contextSHA, premarket, premarket.IssuedAt) != nil {
			return agentpaper.InputSnapshot{}, "", fmt.Errorf("valid same-day premarket decision required")
		}
		if contextValue.IsDailySelection() {
			snapshot.Strategy = premarket.Strategy
		}
		snapshot.PremarketDecisionSHA256, err = fileSHA(config.PremarketDecision)
		if err != nil {
			return agentpaper.InputSnapshot{}, "", err
		}
	} else if config.Phase != agentpaper.PhasePremarket {
		return agentpaper.InputSnapshot{}, "", ErrInvalidRequest
	}
	// The Broker snapshot is captured after the input issuance timestamp. Use a
	// fresh validation clock so a legitimate snapshot from those intervening
	// seconds is not mistaken for future-dated account evidence.
	validationNow := config.Now().In(agentTaipei())
	stage = "validation"
	if err = agentpaper.ValidateInputSnapshotForContext(config.RepositoryRoot, snapshot, contextValue, validationNow); err != nil {
		return agentpaper.InputSnapshot{}, "", err
	}
	raw, err := json.Marshal(snapshot)
	if err != nil {
		return agentpaper.InputSnapshot{}, "", err
	}
	raw = append(raw, '\n')
	stage = "write"
	if err = writeImmutable(config.Output, raw); err != nil {
		return agentpaper.InputSnapshot{}, "", err
	}
	value := sha256.Sum256(raw)
	return snapshot, hex.EncodeToString(value[:]), nil
}

func agentInputMarketRoots(root string, allowed []string) ([]agentpaper.MarketEvidenceRoot, error) {
	result := []agentpaper.MarketEvidenceRoot{}
	for _, relativeRoot := range allowed {
		evidence, err := agentpaper.FingerprintMarketRoot(root, relativeRoot)
		if err != nil {
			return nil, err
		}
		result = append(result, evidence)
	}
	return result, nil
}

func agentInputStrategy(root string, contextValue agentpaper.ExecutionContext) (agentpaper.StrategyBinding, error) {
	definition := filepath.Join(root, "strategies", "library", contextValue.StrategyID(), contextValue.StrategyVersion()+".yaml")
	state := filepath.Join(root, "strategies", "state", contextValue.StrategyID(), contextValue.StrategyVersion()+".json")
	definitionSHA, err := fileSHA(definition)
	if err != nil {
		return agentpaper.StrategyBinding{}, err
	}
	stateSHA, err := fileSHA(state)
	if err != nil {
		return agentpaper.StrategyBinding{}, err
	}
	return agentpaper.StrategyBinding{ID: contextValue.StrategyID(), Version: contextValue.StrategyVersion(), Stage: contextValue.StrategyStage(), DefinitionSHA256: definitionSHA, StateSHA256: stateSHA}, nil
}

func fileSHA(path string) (string, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return "", err
	}
	value := sha256.Sum256(raw)
	return hex.EncodeToString(value[:]), nil
}

func writeImmutable(path string, content []byte) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
		return err
	}
	if current, err := os.ReadFile(path); err == nil {
		if string(current) == string(content) {
			return nil
		}
		return fmt.Errorf("immutable Agent Paper input conflict")
	} else if !os.IsNotExist(err) {
		return err
	}
	temporary := path + ".pending"
	if err := os.WriteFile(temporary, content, 0o440); err != nil {
		return err
	}
	if err := os.Rename(temporary, path); err != nil {
		_ = os.Remove(temporary)
		return err
	}
	return nil
}
