package main

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"github.com/hauwei1108/ai-quant-lab/internal/strategypapereval"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

// shadowLedgerTools is the test seam for the two read-only Tool calls; the
// production daily review builds both from the fixed Strategy CLI adapter.
var shadowLedgerTools = func(root string) (paperday.ShadowLedgerInputs, error) {
	runner, err := toolclient.NewProductionAdapter(root)
	if err != nil {
		return paperday.ShadowLedgerInputs{}, err
	}
	return paperday.ShadowLedgerInputs{Evaluate: strategypapereval.NewAdapter(runner), Fill: runner}, nil
}

// shadowLedgerBudget caps the whole shadow computation: the host runs the
// daily review through a 170 second exec limit and the review itself must
// still report back, so whatever the budget cannot cover is recorded as
// not_observed rather than waited for.
const shadowLedgerBudget = 100 * time.Second

// recordStrategyShadowLedger runs after the day's research review: every
// roster candidate the selector saw for priorDay gets a shadow record.  It
// never fails the review; whatever it could not compute is reported as
// not_observed inside the records and in the returned summary.
func recordStrategyShadowLedger(ctx context.Context, store *opsruntime.Store, root, priorDay string, review opsruntime.DailyResearchReview, now time.Time) (map[string]any, []agentpaper.DailyCandidate) {
	summary := map[string]any{"trading_date": priorDay, "records": 0, "filled": 0, "selector_effect": "none", "paper_effect": "none", "risk_effect": "none", "broker_effect": "none", "live_effect": "none"}
	accepted, found, err := store.AcceptedDailyDecision(ctx, priorDay, agentpaper.PhasePremarket)
	if err != nil {
		summary["status"], summary["reason"] = "failed", "premarket_decision_unreadable"
		return summary, nil
	}
	if !found {
		summary["status"], summary["reason"] = "skipped", "premarket_decision_unavailable"
		return summary, nil
	}
	var input agentpaper.InputSnapshot
	var decision agentpaper.Decision
	var proposal agentpaper.DailyProposal
	if json.Unmarshal(accepted.InputBytes, &input) != nil || json.Unmarshal(accepted.DecisionBytes, &decision) != nil || json.Unmarshal(accepted.ProposalBytes, &proposal) != nil || input.TradingDate != priorDay || decision.TradingDate != priorDay {
		summary["status"], summary["reason"] = "failed", "premarket_decision_invalid"
		return summary, nil
	}
	if len(input.Candidates) == 0 {
		summary["status"], summary["reason"] = "skipped", "no_roster_candidates"
		return summary, nil
	}
	inputs, err := shadowLedgerTools(root)
	if err != nil {
		summary["status"], summary["reason"] = "failed", "strategy_tool_unavailable"
		return summary, input.Candidates
	}
	inputs.Root, inputs.TradingDate, inputs.Candidates, inputs.Proposal, inputs.Decision = root, priorDay, input.Candidates, proposal, decision
	inputs.Regime, inputs.RegimeFound, err = store.DailyRegimeShadow(ctx, priorDay, accepted.ProposalBytes)
	if err != nil {
		inputs.RegimeFound = false
	}
	inputs.ActualByStrategy = map[string]float64{}
	if ledger, ledgerFound, ledgerErr := store.PortfolioLedger(ctx); ledgerErr == nil && ledgerFound {
		for _, closed := range ledger.State.ClosedLots {
			if closed.Lane == multidaypaper.DayLane && closed.OpenedAt.In(portfolioTaipei()).Format(time.DateOnly) == priorDay {
				inputs.ActualByStrategy[closed.StrategyID+"@"+closed.StrategyVersion] += closed.NetPNLTWD
			}
		}
	}
	inputs.SessionEvidencePath = shadowSessionEvidencePath(root, priorDay, decision.Binding.OperationalReleaseID)
	summary["session_evidence"] = inputs.SessionEvidencePath != ""
	summary["regime_shadow"] = inputs.RegimeFound && inputs.Regime.Status == "observed"
	computeCtx, cancelCompute := context.WithTimeout(ctx, shadowLedgerBudget)
	records := paperday.ComputeStrategyShadows(computeCtx, inputs)
	cancelCompute()
	results := make([]map[string]any, 0, len(records))
	filled, missing := 0, []string{}
	for _, record := range records {
		stored, replayed, recordErr := store.RecordStrategyShadow(ctx, record, now)
		entry := map[string]any{"strategy": record.Key(), "selected": record.Selected, "signal": record.Signal.Status, "fill": record.Fill.Status, "reason": firstNonEmpty(record.Fill.Reason, record.Signal.Reason, record.Regime.Reason)}
		if recordErr != nil {
			entry["recorded"] = false
			missing = append(missing, record.Key()+":record_failed")
		} else {
			entry["recorded"], entry["replayed"], entry["revision"] = true, replayed, stored.Revision
		}
		if record.Fill.Status == "filled" && record.Fill.NetPNLTWD != nil {
			filled++
			entry["net_pnl_twd"] = *record.Fill.NetPNLTWD
		}
		if record.Signal.Status != "observed" || record.Fill.Status == "not_observed" {
			missing = append(missing, record.Key()+":"+entry["reason"].(string))
		}
		results = append(results, entry)
	}
	sort.Strings(missing)
	summary["status"], summary["records"], summary["filled"], summary["missing"], summary["strategies"] = "recorded", len(records), filled, missing, results
	return summary, input.Candidates
}

func firstNonEmpty(values ...string) string {
	for _, value := range values {
		if value != "" {
			return value
		}
	}
	return ""
}

// shadowSessionEvidencePath finds the day's operational Session Evidence the
// night lane wrote for the active release; without it the fill stays
// not_observed.  The path is repository relative for the Strategy CLI.
func shadowSessionEvidencePath(root, day, release string) string {
	directory := filepath.Join(root, "workspace", "data", "market", "session-evidence")
	candidates := []string{}
	if release != "" {
		candidates = append(candidates, filepath.Join(directory, "tmf-"+day+"-"+release+".json"))
	}
	matches, _ := filepath.Glob(filepath.Join(directory, "tmf-"+day+"-*.json"))
	sort.Strings(matches)
	candidates = append(candidates, matches...)
	for _, candidate := range candidates {
		info, err := os.Lstat(candidate)
		if err != nil || !info.Mode().IsRegular() || info.Size() == 0 {
			continue
		}
		relative, err := filepath.Rel(root, candidate)
		if err != nil {
			continue
		}
		return filepath.ToSlash(relative)
	}
	return ""
}

// readStrategyShadowLedger is the read-only `shadow-ledger` action behind
// `aiql-agent-paper timeline <date>/shadow`.
func readStrategyShadowLedger(ctx context.Context, dbPath, day string) (map[string]any, error) {
	if _, err := time.Parse(time.DateOnly, day); err != nil {
		return nil, fmt.Errorf("shadow ledger trading date is invalid")
	}
	store, err := opsruntime.OpenReadOnly(ctx, dbPath)
	if err != nil {
		return nil, err
	}
	defer store.Close()
	records, err := store.StrategyShadows(ctx, day)
	if err != nil {
		return nil, err
	}
	summary, err := store.StrategyShadowSummary(ctx, day)
	if err != nil {
		return nil, err
	}
	suspensions, err := store.StrategySuspensions(ctx)
	if err != nil {
		return nil, err
	}
	return map[string]any{"status": "ok", "trading_date": day, "records": records, "summary_through_date": summary, "suspensions": suspensions, "simulation": true, "transaction_authority": false, "selector_effect": "none", "live_effect": "none"}, nil
}
