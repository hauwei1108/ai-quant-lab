package main

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// checkStrategySuspensions runs after the shadow ledger of priorDay is
// recorded: every roster candidate with a frozen baseline is compared with
// its merged actual-or-shadow ledger, and the first breach suspends that one
// strategy.  Without a loadable policy or a baseline nothing is suspended;
// the summary says so instead.
func checkStrategySuspensions(ctx context.Context, store *opsruntime.Store, root, priorDay string, candidates []agentpaper.DailyCandidate, now time.Time) map[string]any {
	summary := map[string]any{"trading_date": priorDay, "suspended": []string{}, "attention": false, "selector_effect": "roster_ineligible_when_suspended", "paper_effect": "none", "risk_effect": "none", "broker_effect": "none", "live_effect": "none"}
	policy, err := paperday.LoadSuspensionPolicy(root)
	if err != nil {
		summary["status"], summary["reason"] = "skipped", "suspension_policy_unavailable"
		return summary
	}
	summary["policy_path"], summary["policy_sha256"] = policy.Path, policy.SHA256
	suspended, strategies := []string{}, []map[string]any{}
	for _, candidate := range candidates {
		id, version := candidate.Strategy.ID, candidate.Strategy.Version
		entry := map[string]any{"strategy": id + "@" + version}
		strategies = append(strategies, entry)
		baseline, ok := policy.Baseline(id, version)
		if !ok {
			entry["status"] = "baseline_unavailable"
			continue
		}
		latest, found, err := store.LatestStrategySuspension(ctx, id, version)
		if err != nil {
			entry["status"], entry["reason"] = "failed", "suspension_unreadable"
			continue
		}
		if found && latest.Status == opsruntime.StrategySuspended {
			entry["status"], entry["since"] = "already_suspended", latest.TradingDate
			continue
		}
		since := ""
		if found {
			since = latest.LedgerSince
		}
		ledger, err := store.StrategyLedger(ctx, id, version, since, priorDay)
		if err != nil {
			entry["status"], entry["reason"] = "failed", "ledger_unreadable"
			continue
		}
		verdict := policy.Evaluate(baseline, ledger)
		entry["ledger_days"], entry["max_drawdown_twd"], entry["consecutive_losses"], entry["verdict"] = ledger.Days, ledger.MaxDrawdownTWD, ledger.ConsecutiveLosses, verdict
		if !verdict.Triggered {
			entry["status"] = "within_limits"
			continue
		}
		value := opsruntime.StrategySuspension{StrategyID: id, StrategyVersion: version, TradingDate: priorDay, Rule: verdict.Rule, Reason: verdict.Reason, ObservedValue: verdict.ObservedValue, Threshold: verdict.Threshold, BaselineValue: verdict.BaselineValue, PolicyPath: policy.Path, PolicySHA256: policy.SHA256, LedgerSHA256: ledger.LedgerSHA256, LedgerDays: ledger.Days, LedgerSince: since}
		stored, replayed, err := store.RecordStrategySuspension(ctx, value, now)
		if err != nil {
			entry["status"], entry["reason"] = "failed", "suspension_record_failed"
			continue
		}
		entry["status"], entry["replayed"], entry["revision"] = "suspended", replayed, stored.Revision
		suspended = append(suspended, id+"@"+version)
	}
	summary["status"], summary["strategies"], summary["suspended"], summary["attention"] = "checked", strategies, suspended, len(suspended) > 0
	return summary
}

// resumeStrategySuspension is the Owner's `aiql-agent-paper resume-strategy`.
func resumeStrategySuspension(ctx context.Context, dbPath, strategyID, version string, now time.Time) (map[string]any, error) {
	if strategyID == "" || version == "" {
		return nil, fmt.Errorf("resume-strategy requires --strategy-id and --strategy-version")
	}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		return nil, err
	}
	defer store.Close()
	day := paperday.PortfolioCalendarDate(now).Format(time.DateOnly)
	resumed, err := store.ResumeStrategySuspension(ctx, strategyID, version, day, now)
	if errors.Is(err, opsruntime.ErrConflict) {
		return map[string]any{"status": "rejected", "reason": "strategy_not_suspended", "strategy": strategyID + "@" + version, "selector_effect": "none", "paper_effect": "none", "live_effect": "none"}, nil
	}
	if err != nil {
		return nil, err
	}
	return map[string]any{"status": "resumed", "suspension": resumed, "ledger_since_exclusive": resumed.LedgerSince, "selector_effect": "roster_eligible_again", "paper_effect": "none", "risk_effect": "none", "broker_effect": "none", "live_effect": "none"}, nil
}
