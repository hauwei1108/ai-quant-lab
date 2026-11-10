package main

import (
	"context"
	"fmt"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
)

// premarketJudgments is one judgment per day candidate of the accepted 08:15
// Decision: the strategy's own intent when the Runtime evaluated it, the
// fallback that skipped evaluation otherwise, and whether its entry became a
// Decision leg (reason decision_leg). No premarket row claims an entry: the
// leg is placed by open-daily at 08:47 and the Host records that outcome as
// the strategy's entry row. The order is the roster order.
func premarketJudgments(snapshot agentpaper.InputSnapshot, proposal agentpaper.DailyProposal, decision agentpaper.Decision) []operationlog.StrategyJudgment {
	legs := map[agentpaper.StrategyBinding]string{}
	for _, leg := range decision.Legs {
		switch leg.Side {
		case agentpaper.SideBuy:
			legs[leg.Strategy] = "long"
		case agentpaper.SideSell:
			legs[leg.Strategy] = "short"
		}
	}
	out := make([]operationlog.StrategyJudgment, 0, len(snapshot.Candidates))
	for _, candidate := range snapshot.Candidates {
		j := operationlog.StrategyJudgment{TradingDate: snapshot.TradingDate, CycleID: decision.CycleID, StrategyID: candidate.Strategy.ID, StrategyVersion: candidate.Strategy.Version, Lane: "day", Phase: "premarket", Source: "runtime_intent"}
		intent, evaluated := proposal.IntentFor(candidate.Strategy)
		switch {
		case evaluated:
			j.RawSignal, j.EffectiveSignal, j.SignalID, j.ArtifactSHA256 = intent.RawSignal, intent.Side, intent.SignalID, intent.ArtifactSHA256
			j.Reason = intent.Reason
			if intent.Side == "long" || intent.Side == "short" {
				if _, accepted := legs[candidate.Strategy]; accepted {
					j.Reason = "decision_leg"
				} else if j.Reason == "" {
					j.Reason = "leg_not_accepted"
				}
			}
			if j.Reason == "" {
				j.Reason = "signal_not_triggered"
			}
		case !candidate.Eligible:
			j.Reason = candidate.Reason
			if j.Reason == "" {
				j.Reason = "candidate_ineligible"
			}
		case legs[candidate.Strategy] != "":
			// A proposal that names its selection without per-strategy
			// intents: the accepted leg is the strategy's own judgment.
			j.RawSignal, j.EffectiveSignal, j.Reason = legs[candidate.Strategy], legs[candidate.Strategy], "decision_leg"
		case proposal.FallbackReason == "":
			j.Reason = "not_selected"
		default:
			j.Source, j.Reason, j.FallbackReason = "fallback", "not_evaluated", proposal.FallbackReason
		}
		if _, err := j.Event(time.Now()); err != nil {
			// A reason outside the token vocabulary still leaves a row, so a
			// strategy never silently disappears from the day's judgments.
			j.Reason, j.SignalID, j.ArtifactSHA256, j.FallbackReason = "reason_unrecorded", "", "", ""
		}
		out = append(out, j)
	}
	return out
}

// recordJudgment writes one Host-side strategy judgment synchronously to the
// canonical Operation Log and reports whether it was durably written.
func recordJudgment(ctx context.Context, path string, judgment operationlog.StrategyJudgment, at time.Time) (operationlog.Event, error) {
	event, err := judgment.Event(at)
	if err != nil {
		return operationlog.Event{}, err
	}
	recorder, err := operationlog.OpenSQLite(path)
	if err != nil {
		return operationlog.Event{}, fmt.Errorf("canonical operation log is unavailable")
	}
	recorder.Record(event)
	closeCtx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	if err = recorder.Close(closeCtx); err != nil || recorder.Dropped() != 0 {
		return operationlog.Event{}, fmt.Errorf("strategy judgment could not be recorded")
	}
	return event, nil
}
