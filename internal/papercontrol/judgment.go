package papercontrol

import (
	"context"
	"strconv"
	"time"
)

// hostJudgment is one strategy's judgment at its entry minute, as the Host
// saw it: the frozen rule's raw answer, whether the Runtime placed the entry
// and the fixed reason otherwise. The 08:15 receiver writes the day
// candidates' premarket rows itself; the Host adds the entry rows of the
// multi-day and day-rule works and of every open-daily leg, through the
// Runtime's own `record-judgment`, so `timeline <date>/judgments` lists every
// roster strategy from one Operation Log.
//
// Recording never sits in a trading path. A work only queues its judgment;
// the queue is written after the tick has finished every work and released
// the portfolio lock, and only when the tick ended without error. A tick that
// ends in error (an unknown order terminal starts the failure flatten) does
// not exec into the container at all: each queued judgment then becomes a
// Host control event, so the record is kept without delaying risk reduction.
type hostJudgment struct {
	tradingDate, strategyID, version, lane, rawSignal, effectiveSignal, reason string
	entered                                                                    bool
}

const (
	judgmentRecordTimeout = 5 * time.Second
	judgmentControlStage  = "portfolio.strategy_judgment"
	judgmentUnrecorded    = "strategy_judgment_unrecorded"
	judgmentVersionUnset  = "unknown"
)

// judgmentForOpen derives the judgment of a long or short rule from the
// tracked open's answer: placed (submitted, opened or filled), a Risk or
// Runtime refusal, or an unknown terminal that must not be read as an entry.
func judgmentForOpen(opened recoveryObject, err error) (string, bool) {
	if err != nil {
		return "entry_terminal_unknown", false
	}
	status := recoveryString(opened, "status")
	if status == "opened" || status == "filled" || status == "submitted" {
		return "entry_" + status, true
	}
	if reason := entryRiskReason(opened, ""); reason != "" {
		return reason, false
	}
	if publicCodePattern.MatchString(status) {
		return "entry_" + status, false
	}
	return "entry_result_invalid", false
}

// legJudgments reads the open-daily answer's legs: one entry row per day
// strategy the accepted Decision carried, with the Runtime's own state.
func legJudgments(tradingDate string, opened recoveryObject, err error) []hostJudgment {
	if err != nil {
		return nil
	}
	legs, _ := opened["legs"].([]any)
	out := []hostJudgment{}
	for _, raw := range legs {
		leg := recoveryMap(raw)
		j := hostJudgment{tradingDate: tradingDate, strategyID: recoveryString(leg, "strategy_id"), version: recoveryString(leg, "strategy_version"), lane: "day"}
		if side := recoveryString(leg, "side"); side == "long" || side == "short" {
			j.rawSignal, j.effectiveSignal = side, side
		}
		state := recoveryString(leg, "state")
		switch {
		case state == "submitted" || state == "filled" || state == "held":
			j.reason, j.entered = "entry_"+state, true
		case state == "rejected" && recoveryString(leg, "risk_reason_code") != "":
			j.reason = recoveryString(leg, "risk_reason_code")
		case publicCodePattern.MatchString(state):
			j.reason = "entry_" + state
		default:
			j.reason = "entry_result_invalid"
		}
		out = append(out, j)
	}
	return out
}

// queueJudgment keeps one judgment for the end of the tick. A missing
// version (the readiness call itself failed) is recorded as unknown rather
// than dropped, so every strategy keeps its row.
func (c *Controller) queueJudgment(j hostJudgment) {
	if c == nil || !recoveryID.MatchString(j.strategyID) || !publicCodePattern.MatchString(j.reason) {
		return
	}
	if !recoveryID.MatchString(j.version) {
		j.version = judgmentVersionUnset
	}
	if j.effectiveSignal != "long" && j.effectiveSignal != "short" {
		j.entered = false
	}
	c.judgments = append(c.judgments, j)
}

// flushJudgments writes the tick's queued judgments. After a failed tick it
// writes control events only; a record that fails also leaves one.
func (c *Controller) flushJudgments(ctx context.Context, tickSucceeded bool) {
	defer func() { _ = recover() }()
	queued := c.judgments
	c.judgments = nil
	for _, j := range queued {
		if !tickSucceeded || c.cfg.Runner == nil {
			c.judgmentControlEvent(j, "tick_failed")
			continue
		}
		args := []string{"exec", c.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-day", "record-judgment", "--environment", "paper", "--operation-log-db", "/var/lib/aiql/operation-log.sqlite3", "--trading-date", j.tradingDate, "--strategy-id", j.strategyID, "--strategy-version", j.version, "--lane", j.lane, "--reason", j.reason, "--entered=" + strconv.FormatBool(j.entered)}
		if j.rawSignal != "" {
			args = append(args, "--raw-signal", j.rawSignal)
		}
		if j.effectiveSignal != "" {
			args = append(args, "--effective-signal", j.effectiveSignal)
		}
		recordCtx, cancel := context.WithTimeout(ctx, judgmentRecordTimeout)
		result, err := c.cfg.Runner.Run(recordCtx, Command{Name: "docker", Args: args, Timeout: judgmentRecordTimeout})
		cancel()
		if err != nil || result.ExitCode != 0 {
			c.judgmentControlEvent(j, "record_failed")
		}
	}
}

// judgmentControlEvent keeps an unrecorded judgment's fixed tokens in the
// day's Host control events, readable through `timeline <date>/control`.
func (c *Controller) judgmentControlEvent(j hostJudgment, cause string) {
	details := map[string]any{"strategy_id": j.strategyID, "strategy_version": j.version, "lane": j.lane, "reason": j.reason, "entered": j.entered, "cause": cause, "trading_date": j.tradingDate}
	if j.rawSignal != "" {
		details["raw_signal"] = j.rawSignal
	}
	event := Event{Stage: judgmentControlStage, Status: "failed", ErrorCode: judgmentUnrecorded, At: c.now(), Details: details}
	recordControlEvent(c.cfg, event)
	if c.cfg.Emit != nil {
		c.cfg.Emit(event)
	}
}
