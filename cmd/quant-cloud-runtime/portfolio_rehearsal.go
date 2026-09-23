package main

import (
	"context"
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
	RepositoryRoot string
	DBPath         string
	ContextPath    string
	SignalPath     string
	Now            func() time.Time
}

type portfolioBrokerFactory func(agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error)

func rehearsePortfolioOpen(ctx context.Context, config portfolioRehearsalConfig) (map[string]any, error) {
	return rehearsePortfolioOpenWithBroker(ctx, config, func(value agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
		return agentpaperexecution.NewShioajiBroker(value)
	})
}

func rehearsePortfolioOpenWithBroker(ctx context.Context, config portfolioRehearsalConfig, newBroker portfolioBrokerFactory) (map[string]any, error) {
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
	cycleID := "agent-paper-" + strings.ReplaceAll(signal.TradingDate, "-", "")
	broker, err := newBroker(agentpaperexecution.ShioajiBrokerConfig{RepositoryRoot: config.RepositoryRoot, WorkspaceRoot: filepath.Join(config.RepositoryRoot, "workspace"), CycleID: cycleID, TaskID: contextValue.TaskID, Now: config.Now})
	if err != nil {
		return nil, err
	}
	if cleanup, ok := broker.(interface{ Cleanup() error }); ok {
		defer cleanup.Cleanup()
	}
	entry, err := agentpaperexecution.ObservePortfolioEntry(ctx, broker, contextValue.ExecutionSession, signal.TradingDate, signal.ContractID, now)
	if err != nil {
		return nil, err
	}
	request, err := contextValue.OpenRequest(signal, entry.PricePoints)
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
	suffix := "day-entry"
	if contextValue.Lane == multidaypaper.MultiDayLane {
		suffix = "multi-day-entry"
	}
	result, err := runtime.RehearseOpen(ctx, agentpaperexecution.PortfolioOpenCommand{ClientOrderID: cycleID + "-" + suffix, TradingDate: signal.TradingDate, Calendar: &calendar, Risk: request})
	if err != nil {
		return nil, err
	}
	return map[string]any{
		"status": result.State, "strategy_id": contextValue.StrategyID, "strategy_version": contextValue.StrategyVersion,
		"lane": contextValue.Lane, "execution_session": contextValue.ExecutionSession, "trading_date": signal.TradingDate,
		"day_lane_flat": result.DayLaneFlat, "multi_day_held": result.MultiDayHeld, "pending_order": result.PendingOrder,
		"broker_order_created": false, "simulation": true, "live_effect": "none",
	}, nil
}
