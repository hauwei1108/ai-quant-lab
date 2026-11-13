package papercontrol

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// runWork runs one due operation. The multi-day lane's entry is one step per
// listed strategy (multi_day.go); every other kind is one step.
func (c *Controller) runWork(ctx context.Context, work paperday.PortfolioWork, b Binding) ([]StepResult, error) {
	if work.Kind == paperday.MultiDayOpenKind && work.Session == "day" && recoveryDate.MatchString(work.TradingDate) {
		return c.openMultiDayLane(ctx, work, b)
	}
	step, err := c.runOne(ctx, work, b)
	return []StepResult{step}, err
}

func (c *Controller) runOne(ctx context.Context, work paperday.PortfolioWork, b Binding) (StepResult, error) {
	step := StepResult{Kind: work.Kind, Status: "succeeded", Session: work.Session, TradingDate: work.TradingDate}
	if work.Session != "day" && work.Session != "night" || !recoveryDate.MatchString(work.TradingDate) {
		return step, fail("control_work_invalid")
	}
	args := []string{"--session", work.Session, "--trading-date", work.TradingDate}
	switch work.Kind {
	case "open":
		if err := c.openGuard(ctx, work, b); err != nil {
			return step, err
		}
		if work.Session == "night" {
			return c.openNight(ctx, work, b)
		}
		_, err := c.runtime(ctx, "paper-day", "ensure-decision", nil, "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3", "--task-context", "/var/lib/aiql/agent-paper-runtime-context.json")
		if err != nil {
			return step, err
		}
		if err := c.openGuard(ctx, work, b); err != nil {
			return step, err
		}
		value, err := c.openRuntime(ctx, work.DeadlineAt, "open-daily", "--selection-context", "/var/lib/aiql/agent-paper-runtime-context.json", "--trading-date", work.TradingDate)
		step.Status = recoveryString(value, "status")
		step.Reason = entryRiskReason(value, "")
		for _, judgment := range legJudgments(work.TradingDate, value, err) {
			c.queueJudgment(judgment)
		}
		return step, err
	case paperday.BasisEvidenceKind:
		return c.captureBasisEvidence(ctx, work), nil
	case paperday.OpeningWeaknessOpenKind:
		return c.openOpeningWeakness(ctx, work, b)
	case paperday.OpeningWeaknessCloseKind:
		return c.closeOpeningWeakness(ctx, work)
	case "poll-risk":
		value, err := c.recovery.runtime(ctx, "poll-risk", args...)
		if err == nil && flatOutage(value) {
			step.Status = flatBrokerUnavailable
			c.noteFlatOutage(ctx, "poll")
		}
		return step, err
	case "close":
		if work.CloseReason != "session_end" && work.CloseReason != "safety_flatten" {
			return step, fail("control_close_reason_invalid")
		}
		value, err := c.recovery.runtime(ctx, "close-day", append(args, "--close-reason", work.CloseReason)...)
		if err == nil && flatOutage(value) {
			step.Status = flatBrokerUnavailable
			c.noteFlatOutage(ctx, "close")
		}
		return step, err
	case "finalize":
		value, err := c.recovery.runtime(ctx, "close-session", args...)
		if err != nil {
			return step, err
		}
		if flatOutage(value) {
			// The close is not recorded and nothing is cleaned: the finalize
			// wake repeats within its window and records it once the Broker
			// answers.
			step.Status = flatBrokerUnavailable
			c.noteFlatOutage(ctx, "finalize")
			return step, nil
		}
		if work.Session == "night" {
			if value["status"] != "session_closed" || value["day_lane_flat"] != true || value["pending_order"] != false {
				return step, fail("session_terminal_invalid")
			}
			raw := recoveryCanonical(value)
			observationCtx, cancel := context.WithTimeout(ctx, 10*time.Second)
			_, observationErr := c.recovery.runtime(observationCtx, "observe-night-session", "--trading-date", work.TradingDate, "--result-sha256", recoveryHash(bytes.TrimSpace(raw)))
			cancel()
			if observationErr != nil {
				step.Status, step.Reason = "session_closed_observation_pending", safeReason(observationErr, "night_observation_failed")
			}
		}
		if err = c.cleanSession(work.TradingDate, work.Session); err != nil {
			step.Reason = "transient_cleanup_failed"
			c.recovery.emit("portfolio.cleanup", "transient_cleanup_failed", 1, nil)
		}
		return step, nil
	default:
		return step, fail("control_work_invalid")
	}
}

func (c *Controller) expectedFlags(b Binding) []string {
	return []string{"--release-id", b.ReleaseID, "--context-sha256", b.ContextSHA256, "--program-sha256", b.ProgramSHA256, "--image-digest", b.ImageDigest}
}

func lastObject(raw []byte) []byte {
	raw = bytes.TrimSpace(raw)
	if i := bytes.LastIndexByte(raw, '\n'); i >= 0 {
		raw = bytes.TrimSpace(raw[i+1:])
	}
	return raw
}

func (c *Controller) nightInputCash(ctx context.Context, work paperday.PortfolioWork, b Binding, stage, code string) (StepResult, error) {
	step := StepResult{Kind: work.Kind, Session: work.Session, TradingDate: work.TradingDate, Status: "input_unavailable_cash", Reason: code}
	if _, err := c.recovery.InputCash(ctx, work.TradingDate); err != nil {
		return step, err
	}
	args := append(c.expectedFlags(b), "--trading-date", work.TradingDate, "--session", "night", "--failure-stage", stage, "--error-code", code)
	if _, err := c.control(ctx, "record-night-input-cash", nil, args...); err != nil {
		return step, err
	}
	return step, nil
}

func (c *Controller) openNight(ctx context.Context, work paperday.PortfolioWork, b Binding) (StepResult, error) {
	step := StepResult{Kind: work.Kind, Session: "night", TradingDate: work.TradingDate, Status: "succeeded"}
	reconciled, err := c.recovery.runtime(ctx, "reconcile", "--session", "night", "--trading-date", work.TradingDate)
	if err != nil {
		return step, err
	}
	if flatOutage(reconciled) {
		// No verified account state, so no entry tonight.
		step.Status, step.Reason = "not_opened", flatBrokerUnavailable
		c.noteFlatOutage(ctx, "night-open")
		return step, nil
	}
	signalDate := work.ScheduledAt.In(paperday.Taipei()).Format(time.DateOnly)
	produced, err := c.capability(ctx, "night-signal", 8*time.Minute, signalDate, work.TradingDate)
	if err != nil {
		stage, code := "night_signal", "tool_failed"
		var detail struct {
			Error struct{ Stage, Code string } `json:"error"`
		}
		if DecodeLastObject(produced.Stdout, &detail) == nil {
			if recoveryHas([]string{"night_instrument", "night_contracts", "night_session_evidence", "night_signal", "night_validation"}, detail.Error.Stage) {
				stage = detail.Error.Stage
			}
			if recoveryHas([]string{"tool_failed", "tool_timeout", "tool_unavailable", "invalid_response", "data_unavailable", "operational_session_evidence_invalid", "operational_session_evidence_incomplete", "operational_session_evidence_hash_mismatch", "operational_session_evidence_aggregate_mismatch"}, detail.Error.Code) {
				code = detail.Error.Code
			}
		}
		return c.nightInputCash(ctx, work, b, stage, code)
	}
	raw := lastObject(produced.Stdout)
	identity := agentpaper.NightSignalBinding{StrategyID: "tmf-day-price-shock-night-reversal", StrategyVersion: "0.2.0", SignalDate: signalDate}
	evidence, err := agentpaper.NewNightSignalEvidence(raw, identity)
	if err != nil {
		return c.nightInputCash(ctx, work, b, "night_validation", "invalid_response")
	}
	summary, err := evidence.Observation(identity)
	if err != nil || summary.OHLCComplete == nil || summary.Category == "unknown" {
		return c.nightInputCash(ctx, work, b, "night_validation", "invalid_response")
	}
	args := append(c.expectedFlags(b), "--trading-date", work.TradingDate, "--session", "night", "--signal-date", signalDate, "--strategy-id", identity.StrategyID, "--strategy-version", identity.StrategyVersion)
	if _, err = c.control(ctx, "record-night-signal", raw, args...); err != nil {
		return step, err
	}
	if summary.RawSignal == "flat" {
		step.Status, step.Reason = summary.Category, summary.DecisionReason
		return step, nil
	}
	if err := c.openGuard(ctx, work, b); err != nil {
		return step, err
	}
	var value struct {
		Data struct {
			Signal struct {
				Near string `json:"signal_near_contract"`
			} `json:"signal"`
		} `json:"data"`
	}
	if json.Unmarshal(raw, &value) != nil || !regexp.MustCompile(`^[0-9]{6}$`).MatchString(value.Data.Signal.Near) {
		return step, fail("night_contract_invalid")
	}
	side := "Buy"
	if summary.RawSignal == "short" {
		side = "Sell"
	}
	signal := recoveryObject{"portfolio_signal_schema_version": 1, "strategy_id": identity.StrategyID, "strategy_version": identity.StrategyVersion, "trading_date": work.TradingDate, "contract_id": "TMF" + value.Data.Signal.Near, "side": side, "observed_at": c.now().Format(time.RFC3339Nano), "regime": "Bull", "regime_confidence": 1.0, "simulation": true, "live_effect": "none"}
	containerPath := "/opt/aiql/workspace/automation/portfolio-signals/" + work.TradingDate + "-night.json"
	hostPath := c.recovery.containerPath(containerPath)
	if err = c.publishSignal(hostPath, signal); err != nil {
		return step, err
	}
	if err := c.openGuard(ctx, work, b); err != nil {
		return step, err
	}
	// The existing Runtime rechecks quote/contract, pending intent, Risk and
	// immutable order identity. The signal observation above grants no order.
	result, err := c.openRuntime(ctx, work.DeadlineAt, "open", "--portfolio-signal", containerPath)
	step.Status, step.Reason = recoveryString(result, "status"), entryRiskReason(result, summary.DecisionReason)
	return step, err
}

func entryRiskReason(result recoveryObject, fallback string) string {
	if result["status"] == "rejected" && result["risk_allowed"] == false && opsruntime.ValidPortfolioRiskRejection(recoveryString(result, "risk_reason_code"), recoveryString(result, "risk_state")) {
		return recoveryString(result, "risk_reason_code")
	}
	if legs, ok := result["legs"].([]any); ok && (result["status"] == "rejected" || result["status"] == "not_opened") {
		for _, raw := range legs {
			leg := recoveryMap(raw)
			if leg["state"] == "rejected" && opsruntime.ValidPortfolioRiskRejection(recoveryString(leg, "risk_reason_code"), recoveryString(leg, "risk_state")) {
				return recoveryString(leg, "risk_reason_code")
			}
		}
	}
	return fallback
}

func (c *Controller) openGuard(ctx context.Context, work paperday.PortfolioWork, binding Binding) error {
	if ctx.Err() != nil {
		return fail("open_cancelled")
	}
	if work.Kind != "open" && work.Kind != paperday.MultiDayOpenKind && work.Kind != paperday.OpeningWeaknessOpenKind || work.ScheduledAt.IsZero() || work.DeadlineAt.IsZero() || !work.DeadlineAt.Equal(work.ScheduledAt.Add(paperday.PortfolioTickTimeout)) || c.now().Before(work.ScheduledAt) || !c.now().Before(work.DeadlineAt) {
		return fail("open_deadline_expired")
	}
	if recoveryExists(c.recovery.gate) {
		return fail("recovery_gate_present")
	}
	if recoveryExists(c.recovery.evidenceInvalidPath()) {
		return fail("runtime_evidence_invalid")
	}
	plan, err := c.plan(ctx)
	if err != nil {
		return err
	}
	if plan.Binding != binding {
		return fail("portfolio_binding_changed")
	}
	if hash, err := recoveryDigest(c.recovery.contextPath); err != nil || hash != binding.ContextSHA256 {
		return fail("portfolio_context_changed")
	}
	if recoveryExists(c.recovery.gate) {
		return fail("recovery_gate_present")
	}
	if !c.now().Before(work.DeadlineAt) {
		return fail("open_deadline_expired")
	}
	return nil
}

func (c *Controller) publishSignal(path string, value recoveryObject) error {
	if info, err := os.Lstat(path); err == nil {
		if !info.Mode().IsRegular() {
			return fail("night_signal_path_invalid")
		}
		raw, err := recoveryRead(path, 32*1024)
		if err != nil {
			return err
		}
		existing, err := recoveryJSON(raw)
		if err != nil {
			return err
		}
		// Repeated wake-ups retain the original timestamp and bytes. They may
		// reuse an identical signal but cannot revise its frozen identity.
		delete(existing, "observed_at")
		expected := recoveryClone(value)
		delete(expected, "observed_at")
		if !recoveryEqual(existing, expected) {
			return fail("night_signal_conflict")
		}
		return nil
	}
	if err := os.MkdirAll(filepath.Dir(path), 0770); err != nil {
		return fail("night_signal_path_invalid")
	}
	if c.cfg.ShareFile != nil {
		if err := c.cfg.ShareFile(filepath.Dir(path)); err != nil {
			return fail("night_signal_path_invalid")
		}
	}
	file, err := os.CreateTemp(filepath.Dir(path), ".night-signal-*")
	if err != nil {
		return fail("night_signal_conflict")
	}
	temporary := file.Name()
	defer os.Remove(temporary)
	_, writeErr := file.Write(recoveryCanonical(value))
	syncErr := file.Sync()
	closeErr := file.Close()
	if writeErr != nil || syncErr != nil || closeErr != nil {
		return fail("night_signal_write_failed")
	}
	if c.cfg.ShareFile != nil {
		if err = c.cfg.ShareFile(temporary); err != nil {
			return fail("night_signal_write_failed")
		}
	}
	if err = os.Chmod(temporary, 0440); err != nil {
		return fail("night_signal_write_failed")
	}
	// Atomic no-replace publication: a crash cannot expose partial canonical
	// bytes or overwrite an earlier signal frozen by another invocation.
	if err = os.Link(temporary, path); err != nil {
		return fail("night_signal_conflict")
	}
	return nil
}

func recoveryClone(value recoveryObject) recoveryObject {
	out := recoveryObject{}
	for key, item := range value {
		out[key] = item
	}
	return out
}
