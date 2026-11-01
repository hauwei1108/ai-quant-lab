package main

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"path/filepath"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

type portfolioRehearsalConfig struct {
	RepositoryRoot      string
	DBPath              string
	ContextPath         string
	SignalPath          string
	InitializeIfMissing bool
	Now                 func() time.Time
}

type portfolioBrokerFactory func(agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error)

func rehearsePortfolioOpen(ctx context.Context, config portfolioRehearsalConfig) (map[string]any, error) {
	return rehearsePortfolioOpenWithBroker(ctx, config, func(value agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
		return agentpaperexecution.NewShioajiBroker(value)
	})
}

func rehearsePortfolioOpenWithBroker(ctx context.Context, config portfolioRehearsalConfig, newBroker portfolioBrokerFactory) (output map[string]any, resultErr error) {
	if config.RepositoryRoot == "" || config.DBPath == "" || config.ContextPath == "" || config.SignalPath == "" || config.Now == nil || newBroker == nil {
		return nil, fmt.Errorf("portfolio rehearsal configuration is incomplete")
	}
	now := config.Now().In(time.FixedZone("Asia/Taipei", 8*60*60))
	contextValue, err := agentpaperexecution.LoadPortfolioRuntimeContext(config.ContextPath, config.RepositoryRoot)
	if err != nil {
		return nil, err
	}
	signal, err := agentpaperexecution.LoadPortfolioSignal(config.SignalPath, contextValue, now)
	if err != nil {
		return nil, err
	}
	calendar, err := tradingcalendar.Load(filepath.Join(config.RepositoryRoot, "rules", "calendars", "taifex-"+signal.TradingDate[:4]+".json"))
	if err != nil {
		return nil, err
	}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: config.DBPath})
	if err != nil {
		return nil, err
	}
	defer store.Close()
	if config.InitializeIfMissing {
		relativeContext, relErr := filepath.Rel(config.RepositoryRoot, config.ContextPath)
		if relErr != nil {
			return nil, relErr
		}
		if err = store.InitializePortfolioRehearsalRelease(ctx, opsruntime.PortfolioRehearsalReleaseInput{ReleaseID: contextValue.OperationalReleaseID, ContextPath: filepath.ToSlash(relativeContext), ContextSHA256: contextValue.SHA256(), At: now}); err != nil {
			return nil, err
		}
	}
	cycleID, err := portfolioRehearsalCycleID(signal.TradingDate)
	if err != nil {
		return nil, err
	}
	broker, err := newBroker(agentpaperexecution.ShioajiBrokerConfig{RepositoryRoot: config.RepositoryRoot, WorkspaceRoot: filepath.Join(config.RepositoryRoot, "workspace"), CycleID: cycleID, TaskID: contextValue.TaskID, Now: config.Now, RehearsalOnly: true})
	if err != nil {
		return nil, err
	}
	if cleanup, ok := broker.(interface{ Cleanup() error }); ok {
		defer func() {
			resultErr = errors.Join(resultErr, cleanup.Cleanup())
		}()
	}
	entry, err := agentpaperexecution.ObservePortfolioEntry(ctx, broker, contextValue.ExecutionSession, signal.TradingDate, signal.ContractID, config.Now)
	if err != nil {
		return nil, err
	}
	// A rehearsal binds one strategy Context without a program; it proves the
	// single-lot path under the legacy one-lot limits and never submits.
	request, err := contextValue.OpenRequest(signal, entry.PricePoints, multidaypaper.PortfolioLimits{})
	if err != nil {
		return nil, err
	}
	caller, err := agentpaperexecution.NewPortfolioCaller(agentpaperexecution.PortfolioCallerConfig{ReleaseID: contextValue.OperationalReleaseID, CycleID: cycleID, SourceSHA256: contextValue.SHA256(), Broker: broker, Store: store, Now: config.Now})
	if err != nil {
		return nil, err
	}
	runtime, err := agentpaperexecution.NewPortfolioRuntime(caller)
	if err != nil {
		return nil, err
	}
	clientOrderID := agentpaperexecution.PortfolioDayEntryID(cycleID, 1)
	if contextValue.Lane == multidaypaper.MultiDayLane {
		clientOrderID = agentpaperexecution.PortfolioMultiDayEntryID(cycleID, 1)
	}
	result, err := runtime.RehearseOpen(ctx, agentpaperexecution.PortfolioOpenCommand{ClientOrderID: clientOrderID, TradingDate: signal.TradingDate, Calendar: &calendar, Risk: request})
	if err != nil {
		return nil, err
	}
	return map[string]any{
		"status": result.State, "strategy_id": contextValue.StrategyID, "strategy_version": contextValue.StrategyVersion,
		"lane": contextValue.Lane, "execution_session": contextValue.ExecutionSession, "trading_date": signal.TradingDate,
		"day_lane_flat": result.DayLaneFlat, "multi_day_held": result.MultiDayHeld, "pending_order": result.PendingOrder,
		"cycle_id": cycleID, "ledger_revision": result.Revision, "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none",
	}, nil
}

func portfolioRehearsalCycleID(tradingDate string) (string, error) {
	var nonce [6]byte
	if _, err := rand.Read(nonce[:]); err != nil {
		return "", err
	}
	return "agent-paper-replay-" + strings.ReplaceAll(tradingDate, "-", "") + "-" + hex.EncodeToString(nonce[:]), nil
}
