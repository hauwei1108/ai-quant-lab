package operationlog

import (
	"fmt"
	"regexp"
	"strings"
	"time"
)

// StrategyJudgmentStage is the Operation Log stage of one roster strategy's
// daily judgment: what the strategy saw, whether it entered and, when it did
// not, the fixed reason. The 08:15 receiver writes one per day candidate after
// it accepts the Decision (fallback days included); the Host writes one per
// multi-day or day-rule strategy after its entry minute. `timeline
// <date>/judgments` reads only this stage, and the per-strategy Paper gates
// (PR #258) count these rows instead of guessing from fills.
const StrategyJudgmentStage = "paper.strategy_judgment"

var (
	judgmentHex = regexp.MustCompile(`^[0-9a-f]{64}$`)
	// judgmentIdentity is a registered strategy id or version: the Host's
	// recoveryID shape, which allows upper case where reason tokens do not.
	judgmentIdentity = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`)
	judgmentLanes    = map[string]bool{"day": true, "multi_day": true}
	judgmentPhase    = map[string]bool{"premarket": true, "entry": true}
	judgmentSides    = map[string]bool{"": true, "long": true, "short": true, "flat": true}
	judgmentFrom     = map[string]bool{"runtime_intent": true, "fallback": true, "host_work": true}
)

// StrategyJudgment is the fixed-token record of one strategy's daily judgment.
// Every string is a token; the raw signal text, paths and prices never enter.
type StrategyJudgment struct {
	TradingDate     string
	CycleID         string
	StrategyID      string
	StrategyVersion string
	// Lane is day or multi_day; Phase is premarket (the 08:15 receiver) or
	// entry (a Host work at its own entry minute).
	Lane, Phase string
	// RawSignal and EffectiveSignal are long, short, flat or empty when the
	// strategy was never evaluated.
	RawSignal, EffectiveSignal string
	// Entered is true only when the Runtime reported the strategy's own entry
	// as placed (submitted, opened, filled or already held). A premarket row
	// never claims it: the Decision leg is executed later by open-daily,
	// whose entry row carries the outcome.
	Entered bool
	// Reason is the fixed code for a day without entry (signal_not_triggered,
	// evaluation_unavailable, not_evaluated, lane_full, ...) or the entry
	// outcome token when the strategy entered.
	Reason string
	// SignalID and ArtifactSHA256 bind the frozen Signal Artifact when one was
	// calculated; FallbackReason names the deterministic fallback that skipped
	// evaluation; Source is runtime_intent, fallback or host_work.
	SignalID, ArtifactSHA256, FallbackReason, Source string
}

// Event turns the judgment into a succeeded Operation Log event, or reports
// which fixed field is out of its vocabulary.
func (j StrategyJudgment) Event(at time.Time) (Event, error) {
	switch {
	case !judgmentIdentity.MatchString(j.StrategyID) || !judgmentIdentity.MatchString(j.StrategyVersion):
		return Event{}, fmt.Errorf("strategy judgment identity is invalid")
	case !judgmentLanes[j.Lane] || !judgmentPhase[j.Phase] || !judgmentFrom[j.Source]:
		return Event{}, fmt.Errorf("strategy judgment lane, phase or source is invalid")
	case !judgmentSides[j.RawSignal] || !judgmentSides[j.EffectiveSignal]:
		return Event{}, fmt.Errorf("strategy judgment signal is invalid")
	case !tokenPattern.MatchString(j.Reason):
		return Event{}, fmt.Errorf("strategy judgment reason is invalid")
	case j.SignalID != "" && !tokenPattern.MatchString(j.SignalID) || j.ArtifactSHA256 != "" && !judgmentHex.MatchString(j.ArtifactSHA256) || j.FallbackReason != "" && !tokenPattern.MatchString(j.FallbackReason):
		return Event{}, fmt.Errorf("strategy judgment binding is invalid")
	case j.Entered && (j.EffectiveSignal != "long" && j.EffectiveSignal != "short"):
		return Event{}, fmt.Errorf("strategy judgment entered without a direction")
	}
	details := map[string]any{"strategy_id": j.StrategyID, "strategy_version": j.StrategyVersion, "lane": j.Lane, "phase": j.Phase, "entered": j.Entered, "reason": j.Reason, "source": j.Source}
	for key, value := range map[string]string{"raw_signal": j.RawSignal, "effective_signal": j.EffectiveSignal, "signal_id": j.SignalID, "artifact_sha256": j.ArtifactSHA256, "fallback_reason": j.FallbackReason} {
		if value != "" {
			details[key] = value
		}
	}
	if parsed, err := time.Parse(time.DateOnly, j.TradingDate); err != nil || parsed.Format(time.DateOnly) != j.TradingDate {
		return Event{}, fmt.Errorf("strategy judgment trading date is invalid")
	}
	cycleID := j.CycleID
	if cycleID == "" {
		cycleID = "agent-paper-" + strings.ReplaceAll(j.TradingDate, "-", "")
	}
	event := Event{Mode: "paper", TradingDate: j.TradingDate, CycleID: cycleID, Component: "decision", Stage: StrategyJudgmentStage, Status: "succeeded", OccurredAt: at, Details: details}
	return Normalize(event)
}
