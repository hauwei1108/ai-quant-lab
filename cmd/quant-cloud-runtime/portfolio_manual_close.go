package main

import (
	"context"
	"fmt"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func closePortfolioAll(ctx context.Context, config portfolioActiveConfig) (map[string]any, error) {
	return closePortfolioAllWithBroker(ctx, config, func(value agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
		return agentpaperexecution.NewShioajiBroker(value)
	})
}

// portfolioLedgerRead returns the stored Portfolio ledger, read-only.
func portfolioLedgerRead(ctx context.Context, db string) (map[string]any, error) {
	store, err := opsruntime.OpenReadOnly(ctx, db)
	if err != nil {
		return nil, err
	}
	defer store.Close()
	ledger, found, err := store.PortfolioLedger(ctx)
	if err != nil {
		return nil, err
	}
	if !found {
		return map[string]any{"status": "not_initialized", "transaction_authority": false, "simulation": true, "live_effect": "none"}, nil
	}
	return map[string]any{"status": "observed", "portfolio_ledger": ledger, "transaction_authority": false, "simulation": true, "live_effect": "none"}, nil
}

func portfolioFlatProof(ctx context.Context, db string) (map[string]any, error) {
	store, err := opsruntime.OpenReadOnly(ctx, db)
	if err != nil {
		return nil, err
	}
	defer store.Close()
	ledger, found, err := store.PortfolioLedger(ctx)
	if err != nil {
		return nil, err
	}
	return map[string]any{"status": "observed", "ledger_initialized": found, "ledger_revision": ledger.Revision, "day_lane_flat": !found || len(ledger.State.Book().Day) == 0, "multi_day_held": found && ledger.State.Book().MultiDay != nil, "pending_order": found && ledger.Pending != nil, "transaction_authority": false, "simulation": true, "live_effect": "none"}, nil
}

func closePortfolioAllWithBroker(ctx context.Context, config portfolioActiveConfig, newBroker portfolioBrokerFactory) (output map[string]any, resultErr error) {
	program, session, _, cycleID, err := loadPortfolioSession(config, true)
	if err != nil || newBroker == nil || (config.CloseReason != "" && config.CloseReason != "safety_flatten") {
		return nil, activePortfolioError(err)
	}
	store, broker, runtime, err := activePortfolioRuntime(ctx, config, program, cycleID, newBroker)
	if err != nil {
		return nil, err
	}
	defer store.Close()
	defer cleanupPortfolioBroker(broker, &resultErr)
	result, err := runtime.CloseAll(ctx, agentpaperexecution.PortfolioManualClose{
		OwnsTask: program.OwnsTask,
		CloseFor: func(held multidaypaper.Position) (agentpaperexecution.PortfolioLaneClose, error) {
			strategy, owned := program.Strategy(held.StrategyID, held.StrategyVersion)
			if !owned {
				return agentpaperexecution.PortfolioLaneClose{}, fmt.Errorf("held strategy is absent from the bound Portfolio program")
			}
			request, err := strategy.CloseRequest(held, session, program.Limits())
			if err != nil {
				return agentpaperexecution.PortfolioLaneClose{}, err
			}
			clientOrderID, err := portfolioExitOrderID(program, cycleID, held, session)
			if err != nil {
				return agentpaperexecution.PortfolioLaneClose{}, err
			}
			return agentpaperexecution.PortfolioLaneClose{ClientOrderID: clientOrderID, Risk: request}, nil
		},
	})
	if err != nil {
		return nil, err
	}
	return activePortfolioOutput(program, result, map[string]any{"cycle_id": cycleID, "trading_date": config.TradingDate, "session": session, "close_reason": "safety_flatten", "all_lanes_flat": result.DayLaneFlat && !result.MultiDayHeld && !result.PendingOrder, "risk_reducing_only": true}), nil
}
