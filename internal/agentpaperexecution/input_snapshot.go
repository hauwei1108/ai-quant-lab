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
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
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
	FailedMarketRoots     []string
	// HostTool replaces the Broker transport in tests; production leaves it
	// nil and reads through the Host Broker gateway.
	HostTool HostToolRunner
}

type inputSnapshotBrokerFactory func(ShioajiBrokerConfig) (*ShioajiBroker, error)

func CaptureAgentPaperInput(ctx context.Context, config AgentInputConfig) (agentpaper.InputSnapshot, string, error) {
	return captureAgentPaperInput(ctx, config, func(value ShioajiBrokerConfig) (*ShioajiBroker, error) {
		if config.HostTool != nil {
			value.HostTool = config.HostTool
		}
		return NewShioajiBroker(value)
	})
}

func captureAgentPaperInput(ctx context.Context, config AgentInputConfig, newBroker inputSnapshotBrokerFactory) (result agentpaper.InputSnapshot, checksum string, err error) {
	if config.Now == nil {
		config.Now = time.Now
	}
	stage := "configuration"
	carriedContracts := 0
	defer func() {
		if err != nil {
			err = fmt.Errorf("input capture %s: %w", stage, err)
		}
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
			event.Details = map[string]any{"market_file_count": count, "market_root_count": len(result.MarketRoots), "carried_multi_day_contracts": carriedContracts}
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
	if !contextValue.IsDailySelection() && len(config.FailedMarketRoots) != 0 {
		return agentpaper.InputSnapshot{}, "", ErrInvalidRequest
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
	if !verifiedAccount(position, now) || !position.OrdersVerified || position.ActiveOrderCount != 0 || position.UnknownOrderCount != 0 {
		return agentpaper.InputSnapshot{}, "", ErrBrokerStateUnknown
	}
	// dayContracts is what the input reports as the Paper position: the lots
	// that today's day-lane decision could add risk to.
	dayContracts := position.Position
	var store *opsruntime.Store
	if contextValue.IsDailySelection() {
		if config.DBPath == "" {
			return agentpaper.InputSnapshot{}, "", ErrInvalidRequest
		}
		stage = "market_evidence"
		store, err = opsruntime.Open(ctx, opsruntime.OpenConfig{Path: config.DBPath})
		if err != nil {
			return agentpaper.InputSnapshot{}, "", err
		}
		defer store.Close()
		// The daily roster shares the account with the multi-day lane. The day
		// lane is free only when the Broker holds exactly the ledger's
		// multi-day lots; any other holding is an unknown account.
		stage = "broker_snapshot"
		if carriedContracts, err = carriedMultiDayContracts(ctx, store, position); err != nil {
			// The Broker answered and the account is not the ledger's.
			DisputeAccount(AccountReconciledPath(config.DBPath))
			return agentpaper.InputSnapshot{}, "", err
		}
		dayContracts = 0
	} else if !validSnapshot(position, now) {
		DisputeAccount(AccountReconciledPath(config.DBPath))
		return agentpaper.InputSnapshot{}, "", ErrBrokerStateUnknown
	}
	stage = "market_evidence"
	failedRoots := append([]string(nil), config.FailedMarketRoots...)
	failed, err := agentpaper.FailedMarketRootSet(contextValue.MarketEvidenceRoots(), failedRoots)
	if err != nil {
		return agentpaper.InputSnapshot{}, "", err
	}
	marketRoots := []agentpaper.MarketEvidenceRoot{}
	for _, root := range contextValue.MarketEvidenceRoots() {
		if failed[root] {
			continue
		}
		evidence, readErr := agentpaper.FingerprintMarketRoot(config.RepositoryRoot, root)
		if readErr != nil {
			if !contextValue.IsDailySelection() {
				return agentpaper.InputSnapshot{}, "", readErr
			}
			failed[root] = true
			failedRoots = append(failedRoots, root)
			continue
		}
		marketRoots = append(marketRoots, evidence)
	}
	sort.Strings(failedRoots)
	cashReason := ""
	if contextValue.IsDailySelection() && config.Phase == agentpaper.PhasePremarket && failed[agentpaper.ActiveDailyRegimeMarketRoot] {
		cashReason = "market_data_unavailable"
	}
	if contextValue.IsDailySelection() && config.CashOnlyReason == "market_data_unavailable" && config.Phase == agentpaper.PhasePremarket {
		cashReason = "market_data_unavailable"
		marketRoots = nil
		failedRoots, failed = nil, map[string]bool{}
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
		FailedMarketRoots:  failedRoots,
		MarketBundleSHA256: config.MarketBundleSHA256,
		Position:           agentpaper.PaperPosition{Verified: true, AsOf: position.AsOf, Contracts: dayContracts, DailyRealizedPNLTWD: position.DailyRealizedPNLTWD, DailyUnrealizedPNLTWD: position.DailyUnrealizedPNLTWD, IdentifiersRedacted: true},
		NewRiskPermitted:   config.Phase == agentpaper.PhasePremarket && dayContracts == 0,
		Simulation:         true, LiveEffect: "none",
	}
	if contextValue.IsDailySelection() {
		snapshot.SchemaVersion = 3
		snapshot.Selection, err = store.DailySelectionSource(ctx, snapshot.TradingDate)
		if err != nil {
			return agentpaper.InputSnapshot{}, "", err
		}
		eligible := 0
		for _, profile := range contextValue.DailyStrategies() {
			candidate := agentpaper.DailyCandidate{DailyStrategy: profile, Eligible: true}
			if proofErr := store.VerifyDailyStrategyEligibility(ctx, config.RepositoryRoot, profile, snapshot.TradingDate); proofErr != nil {
				switch {
				case errors.Is(proofErr, opsruntime.ErrPaperObservationRequired):
					candidate.Eligible, candidate.Reason = false, "paper_observation_missing"
				default:
					return agentpaper.InputSnapshot{}, "", proofErr
				}
			}
			if !agentpaper.CandidateMarketDataAvailable(profile, failed) {
				candidate.Eligible, candidate.Reason = false, "market_data_unavailable"
			}
			if candidate.Eligible {
				eligible++
			}
			snapshot.Candidates = append(snapshot.Candidates, candidate)
		}
		if eligible == 0 && cashReason == "" {
			cashReason = "no_proven_strategy"
			if len(failedRoots) > 0 {
				cashReason = "market_data_unavailable"
			}
		}
		if config.Phase == agentpaper.PhasePremarket {
			if snapshot.Selection.IsCash() && cashReason != "market_data_unavailable" {
				cashReason = "manual_cash"
			}
			snapshot.CashOnlyReason = cashReason
			snapshot.NewRiskPermitted = cashReason == "" && dayContracts == 0
		}
	}
	if config.Phase != agentpaper.PhasePremarket {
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

// carriedMultiDayContracts proves that a daily input's account holds nothing
// in the day lane: the Broker's net per contract equals the ledger's multi-day
// lots (count, side and delivery month), no day lot exists and no order intent
// is pending. It returns how many multi-day contracts are carried. One lot
// more, one lot fewer, the opposite side, an offsetting pair or a holding the
// ledger does not know is ErrBrokerStateUnknown, as every non-flat account was
// before multi-day lots could stay overnight (issue #279).
func carriedMultiDayContracts(ctx context.Context, store *opsruntime.Store, position AccountSnapshot) (int, error) {
	gross := 0
	for _, net := range position.NetByContract {
		if net < 0 {
			net = -net
		}
		gross += net
	}
	if gross != position.CurrentTotalContracts {
		return 0, ErrBrokerStateUnknown
	}
	ledger, found, err := store.PortfolioLedger(ctx)
	if err != nil {
		return 0, err
	}
	if !found {
		if gross != 0 {
			return 0, ErrBrokerStateUnknown
		}
		return 0, nil
	}
	book := ledger.State.Book()
	if ledger.Pending != nil || book.Validate() != nil || !book.CarriesOnlyMultiDay(position.NetByContract) {
		return 0, ErrBrokerStateUnknown
	}
	return gross, nil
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
