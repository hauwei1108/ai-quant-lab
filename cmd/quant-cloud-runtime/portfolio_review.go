package main

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

type portfolioReviewCommandConfig struct {
	Action, RepositoryRoot, DBPath, ProgramPath string
	TradingDate, SignalDate, SignalSide         string
	SignalSHA, ResultSHA                        string
	TargetEventHash, CorrectionReason           string
	StrategyID, StrategyVersion                 string
	Now                                         func() time.Time
}

func runPortfolioReviewCommand(ctx context.Context, config portfolioReviewCommandConfig) (map[string]any, error) {
	if config.Now == nil {
		return nil, fmt.Errorf("Portfolio review clock is unavailable")
	}
	now := config.Now().In(paperday.Taipei())
	if config.Action == "daily-review" {
		return runPortfolioDailyReview(ctx, config, now)
	}
	if config.Action == "invalidate-review-source" {
		store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: config.DBPath})
		if err != nil {
			return nil, err
		}
		defer store.Close()
		targetDay, err := store.PortfolioReviewSourceDate(ctx, config.TargetEventHash)
		if err != nil {
			return nil, err
		}
		if err := store.InvalidatePortfolioReviewSource(ctx, config.TargetEventHash, config.CorrectionReason, now); err != nil {
			return nil, err
		}
		dates := []string{}
		recorded, err := store.PortfolioReviewRecorded(ctx, targetDay)
		if err != nil {
			return nil, err
		}
		if recorded {
			dates = append(dates, targetDay)
		}
		following, err := store.FollowingPortfolioReviewDates(ctx, targetDay)
		if err != nil {
			return nil, err
		}
		dates = append(dates, following...)
		revisions := []map[string]any{}
		notificationDue := false
		for _, day := range dates {
			binding, bindingErr := store.PortfolioReviewBindingForDate(ctx, day)
			if bindingErr != nil {
				return nil, bindingErr
			}
			parsed, parseErr := time.ParseInLocation(time.DateOnly, day, paperday.Taipei())
			if parseErr != nil {
				return nil, parseErr
			}
			calendar, loadErr := tradingcalendar.Load(filepath.Join(config.RepositoryRoot, "rules", "calendars", "taifex-"+day[:4]+".json"))
			if loadErr != nil {
				return nil, loadErr
			}
			previous, previousErr := paperday.PriorTradingDate(config.RepositoryRoot, parsed)
			if previousErr != nil {
				return nil, previousErr
			}
			review, reviewErr := store.RunPortfolioDailyResearchReview(ctx, day, previous.Format(time.DateOnly), now, calendar, binding)
			if reviewErr != nil {
				return nil, reviewErr
			}
			revisions = append(revisions, map[string]any{"trading_date": day, "review_id": review.ReviewID, "revision": review.Revision, "status": review.Status, "notification_due": review.NotificationDue, "missing_evidence": review.MissingEvidence})
			notificationDue = notificationDue || review.NotificationDue
		}
		return map[string]any{"status": "review_source_invalidated", "target_event_hash": config.TargetEventHash, "revised_reviews": revisions, "notification_due": notificationDue, "transaction_authority": false, "live_effect": "none"}, nil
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
	case "observe-night-signal":
		resolved, err := portfolioExchangeDate(config.RepositoryRoot, "night", now)
		if err != nil || resolved["status"] != "resolved" || resolved["trading_date"] != config.TradingDate || config.SignalDate != now.Format(time.DateOnly) {
			return nil, fmt.Errorf("night signal date is outside the active exchange session")
		}
		if _, ok := program.Strategy(config.StrategyID, config.StrategyVersion); !ok || config.TradingDate == "" {
			return nil, fmt.Errorf("night signal strategy is outside the active Program")
		}
		value := opsruntime.PortfolioNightSignalObservation{TradingDate: config.TradingDate, SignalDate: config.SignalDate, ReleaseID: program.OperationalReleaseID, ProgramSHA256: program.SHA256(), StrategyID: config.StrategyID, StrategyVersion: config.StrategyVersion, RawSignal: config.SignalSide, SourceSHA256: config.SignalSHA, ObservedAt: now}
		if err := store.RecordPortfolioNightSignal(ctx, value); err != nil {
			return nil, err
		}
		return map[string]any{"status": "night_signal_observed", "trading_date": config.TradingDate, "transaction_authority": false, "live_effect": "none"}, nil
	case "observe-night-session":
		resolved, err := portfolioExchangeDate(config.RepositoryRoot, "night", now)
		if err != nil || resolved["status"] != "resolved" || resolved["trading_date"] != config.TradingDate {
			return nil, fmt.Errorf("night session date is outside the active exchange session")
		}
		ledger, found, err := store.PortfolioLedger(ctx)
		if err != nil || !found || ledger.Revision == 0 || ledger.Pending != nil || ledger.State.Book().Day != nil || config.TradingDate == "" {
			return nil, fmt.Errorf("night session ledger is not safely flat: %w", err)
		}
		value := opsruntime.PortfolioNightSessionObservation{TradingDate: config.TradingDate, ReleaseID: program.OperationalReleaseID, ProgramSHA256: program.SHA256(), LedgerRevision: ledger.Revision, ResultSHA256: config.ResultSHA, CompletedAt: now}
		if err := store.RecordPortfolioNightSession(ctx, value); err != nil {
			return nil, err
		}
		return map[string]any{"status": "night_session_observed", "trading_date": config.TradingDate, "ledger_revision": ledger.Revision, "transaction_authority": false, "live_effect": "none"}, nil
	default:
		return nil, fmt.Errorf("unsupported Portfolio review action")
	}
}

func runPortfolioDailyReview(ctx context.Context, config portfolioReviewCommandConfig, now time.Time) (map[string]any, error) {
	day := now.Format(time.DateOnly)
	if config.TradingDate != "" {
		day = config.TradingDate
	}
	parsed, parseErr := time.ParseInLocation(time.DateOnly, day, paperday.Taipei())
	if parseErr != nil || parsed.Format(time.DateOnly) != day {
		return nil, fmt.Errorf("Portfolio review date is invalid")
	}
	calendar, err := tradingcalendar.Load(filepath.Join(config.RepositoryRoot, "rules", "calendars", "taifex-"+day[:4]+".json"))
	if err != nil {
		return nil, fmt.Errorf("Portfolio review trading calendar is unavailable: %w", err)
	}
	open, err := calendar.IsTradingDate(parsed)
	if err != nil {
		return nil, err
	}
	if !open && config.TradingDate == "" {
		return map[string]any{"status": "skipped_non_trading_day", "live_effect": "none"}, nil
	}
	previous, err := paperday.PriorTradingDate(config.RepositoryRoot, parsed)
	if err != nil {
		return nil, err
	}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: config.DBPath})
	if err != nil {
		return nil, err
	}
	defer store.Close()
	binding := opsruntime.PortfolioReviewBinding{}
	recorded, err := store.PortfolioReviewRecorded(ctx, day)
	if err != nil {
		return nil, err
	}
	if recorded {
		binding, err = store.PortfolioReviewBindingForDate(ctx, day)
		if err != nil {
			return nil, err
		}
	}
	if binding.ReleaseID == "" && config.ProgramPath != "" {
		program, programErr := agentpaperexecution.LoadActivePortfolioProgramContext(config.ProgramPath, config.RepositoryRoot, os.Getenv("AIQL_IMAGE_DIGEST"), now)
		if programErr == nil {
			binding = opsruntime.PortfolioReviewBinding{ReleaseID: program.OperationalReleaseID, ProgramSHA256: program.SHA256(), Strategies: program.StrategyKeys()}
		}
	}
	review, err := store.RunPortfolioDailyResearchReview(ctx, day, previous.Format(time.DateOnly), now, calendar, binding)
	if errors.Is(err, opsruntime.ErrDailyReviewNotApplicable) {
		return map[string]any{"status": "skipped_inactive_period", "trading_date": day, "transaction_authority": false, "live_effect": "none"}, nil
	}
	if err != nil {
		return nil, err
	}
	return map[string]any{"status": "review_recorded", "trading_date": day, "review_id": review.ReviewID, "review_status": review.Status, "notification_due": review.NotificationDue, "revision": review.Revision, "simulation": true, "transaction_authority": false, "live_effect": "none"}, nil
}
