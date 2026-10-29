package main

import (
	"context"
	"fmt"
	"os"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

type portfolioReviewCommandConfig struct {
	Action, RepositoryRoot, DBPath, ProgramPath string
	TradingDate, ResultSHA                      string
	TargetEventHash, CorrectionReason           string
	Now                                         func() time.Time
}

func runPortfolioReviewCommand(ctx context.Context, config portfolioReviewCommandConfig) (map[string]any, error) {
	if config.Now == nil {
		return nil, fmt.Errorf("Portfolio review clock is unavailable")
	}
	now := config.Now().In(paperday.Taipei())
	if config.Action == "invalidate-review-source" {
		store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: config.DBPath})
		if err != nil {
			return nil, err
		}
		defer store.Close()
		if err := store.InvalidatePortfolioReviewSource(ctx, config.TargetEventHash, config.CorrectionReason, now); err != nil {
			return nil, err
		}
		return map[string]any{"status": "review_source_invalidated", "target_event_hash": config.TargetEventHash, "transaction_authority": false, "live_effect": "none"}, nil
	}
	program, err := agentpaperexecution.LoadActivePortfolioProgramContext(config.ProgramPath, config.RepositoryRoot, os.Getenv("AIQL_IMAGE_DIGEST"), now)
	if err != nil {
		return nil, fmt.Errorf("active Portfolio Program is invalid: %w", err)
	}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: config.DBPath})
	if err != nil {
		return nil, err
	}
	defer store.Close()
	if err := store.VerifyPortfolioRelease(ctx, program.OperationalReleaseID); err != nil {
		return nil, err
	}
	switch config.Action {
	case "observe-night-session":
		resolved, err := portfolioExchangeDate(config.RepositoryRoot, "night", now)
		if err != nil || resolved["status"] != "resolved" || resolved["trading_date"] != config.TradingDate {
			return nil, fmt.Errorf("night session date is outside the active exchange session")
		}
		ledger, found, err := store.PortfolioLedger(ctx)
		if err != nil || !found || ledger.Revision == 0 || ledger.Pending != nil || len(ledger.State.Book().Day) > 0 || config.TradingDate == "" {
			return nil, fmt.Errorf("night session ledger is not safely flat: %w", err)
		}
		value := opsruntime.PortfolioNightSessionObservation{TradingDate: config.TradingDate, ReleaseID: program.OperationalReleaseID, ProgramSHA256: program.SHA256(), LedgerRevision: ledger.Revision, ResultSHA256: config.ResultSHA, CompletedAt: now}
		if err := store.RecordPortfolioNightSession(ctx, value); err != nil {
			return nil, err
		}
		return map[string]any{"status": "night_session_observed", "trading_date": config.TradingDate, "current_ledger_revision": ledger.Revision, "first_close_evidence_retained": true, "transaction_authority": false, "live_effect": "none"}, nil
	default:
		return nil, fmt.Errorf("unsupported Portfolio review action")
	}
}
