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
	"sort"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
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
}

type inputSnapshotBrokerFactory func(ShioajiBrokerConfig) (*ShioajiBroker, error)

func CaptureAgentPaperInput(ctx context.Context, config AgentInputConfig) (agentpaper.InputSnapshot, string, error) {
	return captureAgentPaperInput(ctx, config, NewShioajiBroker)
}

func captureAgentPaperInput(ctx context.Context, config AgentInputConfig, newBroker inputSnapshotBrokerFactory) (agentpaper.InputSnapshot, string, error) {
	if config.RepositoryRoot == "" || config.WorkspaceRoot == "" || config.TaskContextPath == "" || config.Output == "" || len(config.MarketBundleSHA256) != 64 {
		return agentpaper.InputSnapshot{}, "", ErrInvalidRequest
	}
	if config.Now == nil {
		config.Now = time.Now
	}
	now := config.Now().In(agentTaipei())
	calendar, err := tradingcalendar.Load(filepath.Join(config.RepositoryRoot, "rules", "calendars", "taifex-"+now.Format("2006")+".json"))
	if err != nil {
		return agentpaper.InputSnapshot{}, "", fmt.Errorf("official trading calendar required")
	}
	tradable, err := calendar.IsTradingDate(now)
	if err != nil || !tradable {
		return agentpaper.InputSnapshot{}, "", fmt.Errorf("official trading date required")
	}
	contextValue, contextSHA, err := agentpaper.LoadRuntimeContext(config.TaskContextPath, config.RepositoryRoot, config.RunningImageDigest, now)
	if err != nil {
		return agentpaper.InputSnapshot{}, "", fmt.Errorf("active Agent Paper context required")
	}
	cycleID := "agent-paper-" + now.Format("20060102")
	broker, err := newBroker(ShioajiBrokerConfig{RepositoryRoot: config.RepositoryRoot, WorkspaceRoot: config.WorkspaceRoot, CycleID: cycleID, TaskID: contextValue.TaskID, Now: config.Now})
	if err != nil {
		return agentpaper.InputSnapshot{}, "", err
	}
	if !config.PreserveBrokerContext {
		defer broker.Cleanup()
	}
	position, err := broker.Snapshot(ctx, cycleID)
	if err != nil {
		return agentpaper.InputSnapshot{}, "", errors.Join(ErrBrokerStateUnknown, err)
	}
	if !position.Verified {
		return agentpaper.InputSnapshot{}, "", ErrBrokerStateUnknown
	}
	marketFiles, err := agentInputMarketFiles(config.RepositoryRoot)
	if err != nil {
		return agentpaper.InputSnapshot{}, "", err
	}
	strategy, err := agentInputStrategy(config.RepositoryRoot, contextValue)
	if err != nil {
		return agentpaper.InputSnapshot{}, "", err
	}
	snapshot := agentpaper.InputSnapshot{
		SchemaVersion: 1, TradingDate: now.Format(time.DateOnly), Phase: config.Phase,
		IssuedAt: now, ExpiresAt: now.Add(25 * time.Minute), OperationalReleaseID: contextValue.OperationalReleaseID,
		ExactImageDigest: config.RunningImageDigest, TaskContextSHA256: contextSHA, Strategy: strategy,
		MarketFiles:        marketFiles,
		MarketBundleSHA256: config.MarketBundleSHA256,
		Position:           agentpaper.PaperPosition{Verified: true, AsOf: position.AsOf, Contracts: position.Position, DailyRealizedPNLTWD: position.DailyRealizedPNLTWD, DailyUnrealizedPNLTWD: position.DailyUnrealizedPNLTWD, IdentifiersRedacted: true},
		NewRiskPermitted:   config.Phase == agentpaper.PhasePremarket && position.Position == 0,
		Simulation:         true, LiveEffect: "none",
	}
	if config.Phase == agentpaper.PhaseIntraday {
		snapshot.ExpiresAt = now.Add(10 * time.Minute)
		snapshot.IntradayQuote, err = broker.IntradayQuote(ctx)
		if err != nil {
			return agentpaper.InputSnapshot{}, "", err
		}
		premarket, loadErr := agentpaper.LoadDecision(config.PremarketDecision)
		if loadErr != nil || premarket.Phase != agentpaper.PhasePremarket || premarket.TradingDate != snapshot.TradingDate || agentpaper.ValidateDecision(config.RepositoryRoot, premarket, premarket.IssuedAt) != nil || agentpaper.ValidateContextDecision(contextValue, contextSHA, premarket) != nil {
			return agentpaper.InputSnapshot{}, "", fmt.Errorf("valid same-day premarket decision required")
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
	if err = agentpaper.ValidateInputSnapshot(config.RepositoryRoot, snapshot, validationNow); err != nil {
		return agentpaper.InputSnapshot{}, "", err
	}
	raw, err := json.Marshal(snapshot)
	if err != nil {
		return agentpaper.InputSnapshot{}, "", err
	}
	raw = append(raw, '\n')
	if err = writeImmutable(config.Output, raw); err != nil {
		return agentpaper.InputSnapshot{}, "", err
	}
	value := sha256.Sum256(raw)
	return snapshot, hex.EncodeToString(value[:]), nil
}

func agentInputMarketFiles(root string) ([]agentpaper.EvidenceFile, error) {
	allowed := []string{
		"workspace/data/market/finmind/TaiwanFuturesDaily/TMF",
		"workspace/data/market/finmind/InstitutionalDerivatives/TX-INSTITUTIONAL",
	}
	result := []agentpaper.EvidenceFile{}
	for _, relativeRoot := range allowed {
		absoluteRoot := filepath.Join(root, filepath.FromSlash(relativeRoot))
		err := filepath.WalkDir(absoluteRoot, func(path string, entry os.DirEntry, walkErr error) error {
			if walkErr != nil {
				return walkErr
			}
			if entry.IsDir() {
				return nil
			}
			extension := strings.ToLower(filepath.Ext(path))
			if extension != ".json" && extension != ".jsonl" {
				return nil
			}
			relative, relErr := filepath.Rel(root, path)
			if relErr != nil {
				return relErr
			}
			checksum, hashErr := fileSHA(path)
			if hashErr != nil {
				return hashErr
			}
			result = append(result, agentpaper.EvidenceFile{Path: filepath.ToSlash(relative), SHA256: checksum})
			return nil
		})
		if err != nil {
			return nil, fmt.Errorf("market evidence unavailable: %w", err)
		}
	}
	sort.Slice(result, func(i, j int) bool { return result[i].Path < result[j].Path })
	if len(result) == 0 || len(result) > 128 {
		return nil, fmt.Errorf("market evidence count is invalid")
	}
	return result, nil
}

func agentInputStrategy(root string, contextValue agentpaper.RuntimeContext) (agentpaper.StrategyBinding, error) {
	definition := filepath.Join(root, "strategies", "library", contextValue.EligibleStrategyID, contextValue.EligibleStrategyVersion+".yaml")
	state := filepath.Join(root, "strategies", "state", contextValue.EligibleStrategyID, contextValue.EligibleStrategyVersion+".json")
	definitionSHA, err := fileSHA(definition)
	if err != nil {
		return agentpaper.StrategyBinding{}, err
	}
	stateSHA, err := fileSHA(state)
	if err != nil {
		return agentpaper.StrategyBinding{}, err
	}
	return agentpaper.StrategyBinding{ID: contextValue.EligibleStrategyID, Version: contextValue.EligibleStrategyVersion, Stage: "experimental_paper", DefinitionSHA256: definitionSHA, StateSHA256: stateSHA}, nil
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
