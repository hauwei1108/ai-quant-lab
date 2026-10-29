package papercontrol

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

const decisionContextPath = "/var/lib/aiql/agent-paper-runtime-context.json"

func decisionWork(p planResponse, phase string, now time.Time) (paperday.PortfolioWork, string, error) {
	action := paperday.ActionPremarketDecision
	if phase == "intraday" {
		action = paperday.ActionIntradayDecision
	} else if phase != "premarket" {
		return paperday.PortfolioWork{}, "", fail("decision_phase_invalid")
	}
	directive, err := p.Plan.Resolve(action, now)
	if err != nil {
		if !directive.DeadlineAt.IsZero() && !now.Before(directive.DeadlineAt) {
			return paperday.PortfolioWork{}, "deadline", nil
		}
		if !directive.DueAt.IsZero() && now.Before(directive.DueAt) {
			return paperday.PortfolioWork{}, "not_due", nil
		}
		return paperday.PortfolioWork{}, "", fail("decision_plan_invalid")
	}
	for _, work := range p.Work {
		if work.Kind != phase+"-decision" {
			continue
		}
		if !work.Independent || work.Session != "day" || work.TradingDate != now.Format(time.DateOnly) || !work.ScheduledAt.Equal(directive.DueAt) || !work.DeadlineAt.Equal(directive.DeadlineAt) {
			return work, "", fail("decision_work_invalid")
		}
		return work, "", nil
	}
	return paperday.PortfolioWork{}, "", fail("decision_work_missing")
}

func (c *Controller) decisionGuard(ctx context.Context, binding Binding, phase string, work paperday.PortfolioWork) error {
	if ctx.Err() != nil {
		return fail("decision_interrupted")
	}
	if !c.now().Before(work.DeadlineAt) {
		return fail("decision_deadline")
	}
	if recoveryExists(c.recovery.gate) {
		return fail("decision_gate_present")
	}
	p, err := c.plan(ctx)
	if err != nil {
		return err
	}
	if p.Binding != binding {
		return fail("decision_binding_changed")
	}
	current, skip, err := decisionWork(p, phase, c.now())
	if err != nil {
		return err
	}
	if skip != "" || current.TradingDate != work.TradingDate || !current.DeadlineAt.Equal(work.DeadlineAt) {
		return fail("decision_deadline")
	}
	digest, err := recoveryDigest(c.recovery.contextPath)
	if err != nil || digest != binding.ContextSHA256 {
		return fail("decision_context_changed")
	}
	return nil
}

func (c *Controller) decisionSleep(ctx context.Context, d time.Duration) error {
	if c.cfg.Sleep != nil {
		return c.cfg.Sleep(ctx, d)
	}
	timer := time.NewTimer(d)
	defer timer.Stop()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-timer.C:
		return nil
	}
}

func (c *Controller) restoreDecision(ctx context.Context, day, phase string) (bool, error) {
	result, err := c.runtime(ctx, "paper-day", "restore-decision", nil, "--environment", "paper", "--db", "/var/lib/aiql/runtime.sqlite3", "--repository-root", "/opt/aiql", "--task-context", decisionContextPath, "--trading-date", day, "--phase", phase)
	if err != nil {
		return false, err
	}
	var response struct {
		Status     string `json:"status"`
		Restored   *bool  `json:"restored"`
		LiveEffect string `json:"live_effect"`
	}
	if DecodeLastObject(result.Stdout, &response) != nil || response.Status != "observed" || response.Restored == nil || response.LiveEffect != "none" {
		return false, fail("decision_restore_invalid")
	}
	return *response.Restored, nil
}

func decisionInput(path, phase, day string, binding Binding, now time.Time) (agentpaper.InputSnapshot, error) {
	raw, err := readBounded(path, 128*1024)
	if err != nil {
		return agentpaper.InputSnapshot{}, err
	}
	var input agentpaper.InputSnapshot
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	var trailing any
	if decoder.Decode(&input) != nil || decoder.Decode(&trailing) != io.EOF || input.SchemaVersion != 3 || string(input.Phase) != phase || input.TradingDate != day || input.OperationalReleaseID != binding.ReleaseID || input.ExactImageDigest != binding.ImageDigest || input.TaskContextSHA256 != binding.ContextSHA256 || !input.Simulation || input.LiveEffect != "none" || !input.Position.Verified || input.IssuedAt.IsZero() || input.IssuedAt.After(now) || !now.Before(input.ExpiresAt) {
		return input, fail("decision_input_invalid")
	}
	return input, nil
}

type decisionDirectoryOwner struct {
	info     os.FileInfo
	resolved string
}

func (c *Controller) decisionDirectory(inbox, day, phase, invocation string) (string, *decisionDirectoryOwner, error) {
	if !recoveryDate.MatchString(day) || !controlInvocation(invocation) || phase != "premarket" && phase != "intraday" {
		return "", nil, fail("decision_directory_invalid")
	}
	parent := filepath.Join(inbox, day, "workers")
	if err := os.MkdirAll(parent, 0700); err != nil {
		return "", nil, fail("decision_directory_unavailable")
	}
	base, err := filepath.EvalSymlinks(inbox)
	if err != nil {
		return "", nil, fail("decision_directory_invalid")
	}
	resolvedParent, err := filepath.EvalSymlinks(parent)
	if err != nil || filepath.Clean(resolvedParent) != filepath.Join(base, day, "workers") {
		return "", nil, fail("decision_directory_invalid")
	}
	if c.cfg.ShareFile != nil {
		if err := c.cfg.ShareFile(parent); err != nil {
			return "", nil, fail("decision_directory_unavailable")
		}
	}
	path := filepath.Join(parent, phase+"-"+invocation)
	if err := os.Mkdir(path, 0700); err != nil {
		return "", nil, fail("decision_directory_busy")
	}
	info, err := os.Lstat(path)
	if err != nil {
		return "", nil, fail("decision_directory_unavailable")
	}
	resolved, err := filepath.EvalSymlinks(path)
	if err != nil || filepath.Clean(resolved) != filepath.Join(resolvedParent, filepath.Base(path)) {
		return "", nil, fail("decision_directory_invalid")
	}
	if c.cfg.ShareFile != nil {
		if err := c.cfg.ShareFile(path); err != nil {
			_ = os.Remove(path)
			return "", nil, fail("decision_directory_unavailable")
		}
	}
	return path, &decisionDirectoryOwner{info: info, resolved: resolved}, nil
}

func cleanDecisionDirectory(path string, owned *decisionDirectoryOwner) error {
	current, err := os.Lstat(path)
	if os.IsNotExist(err) {
		return nil
	}
	if err != nil || owned == nil || !current.IsDir() || current.Mode()&os.ModeSymlink != 0 || !os.SameFile(current, owned.info) {
		return fail("decision_cleanup_identity_changed")
	}
	resolved, err := filepath.EvalSymlinks(path)
	if err != nil || resolved != owned.resolved {
		return fail("decision_cleanup_identity_changed")
	}
	return os.RemoveAll(path)
}

// Decide owns exactly one isolated worker receipt. It never acquires the
// Portfolio, recovery or independent-safety locks while input/model work runs.
func (c *Controller) Decide(ctx context.Context, phase string) (out Outcome, resultErr error) {
	if c == nil || ctx == nil || phase != "premarket" && phase != "intraday" {
		return out, fail("decision_configuration_invalid")
	}
	out = c.outcome(phase+"-decision", "failed", "", Binding{})
	p, err := c.plan(ctx)
	if err != nil {
		return out, err
	}
	out.Binding = p.Binding
	work, skip, err := decisionWork(p, phase, c.now())
	if err != nil {
		return out, err
	}
	// Check the due window before restoring any missing premarket transport.
	if skip != "" {
		out.Status = "skipped"
		out.Reason = skip
		return out, nil
	}
	out.TradingDate, out.Session = work.TradingDate, work.Session
	if recoveryExists(c.recovery.gate) {
		out.Status, out.Reason = "deferred_control", "recovery_gate_present"
		return out, nil
	}
	if _, found, err := c.worker(ctx, p.Binding, work.TradingDate, phase); err != nil {
		return out, err
	} else if found {
		out.Status, out.Reason = "already_started", "worker_receipt_exists"
		return out, nil
	}
	invocation := c.cfg.Configuration["INVOCATION_ID"]
	if !controlInvocation(invocation) {
		return out, fail("decision_invocation_unavailable")
	}
	receipt := opsruntime.PaperWorkerReceipt{ReleaseID: p.Binding.ReleaseID, TradingDate: work.TradingDate, Phase: phase, ContextSHA256: p.Binding.ContextSHA256, ProgramSHA256: p.Binding.ProgramSHA256, ImageDigest: p.Binding.ImageDigest, InvocationID: invocation, ScheduledAt: work.ScheduledAt, DeadlineAt: work.DeadlineAt, StartedAt: c.now()}
	raw, _ := json.Marshal(receipt)
	claim, err := c.control(ctx, "start-worker", raw)
	if err != nil {
		return out, err
	}
	var claimed struct {
		Status  string                        `json:"status"`
		Claimed *bool                         `json:"claimed"`
		Receipt opsruntime.PaperWorkerReceipt `json:"receipt"`
	}
	if DecodeLastObject(claim.Stdout, &claimed) != nil || claimed.Status != "observed" || claimed.Claimed == nil {
		return out, fail("decision_claim_invalid")
	}
	if !*claimed.Claimed {
		out.Status, out.Reason = "already_started", "worker_receipt_exists"
		return out, nil
	}
	stored := claimed.Receipt
	if stored.ReleaseID != receipt.ReleaseID || stored.ContextSHA256 != receipt.ContextSHA256 || stored.ProgramSHA256 != receipt.ProgramSHA256 || stored.ImageDigest != receipt.ImageDigest || stored.InvocationID != invocation || stored.TradingDate != work.TradingDate || stored.Phase != phase || !stored.StartedAt.Equal(receipt.StartedAt) || !stored.ScheduledAt.Equal(work.ScheduledAt) || !stored.DeadlineAt.Equal(work.DeadlineAt) || stored.Status != "running" {
		return out, fail("decision_claim_binding_invalid")
	}
	receipt = stored
	terminalStatus, terminalReason, terminalExit := "failed", "worker_failed", 1
	defer func() {
		if resultErr != nil && (ctx.Err() != nil || !c.now().Before(work.DeadlineAt)) {
			terminalReason = "worker_interrupted"
			if ctx.Err() == nil {
				terminalReason = "worker_timeout"
			}
		}
		receipt.Status, receipt.Reason, receipt.ExitCode, receipt.CompletedAt = terminalStatus, terminalReason, terminalExit, c.now()
		raw, _ := json.Marshal(receipt)
		finishCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 15*time.Second)
		defer cancel()
		// Do not require a still-live Context to record a started worker's end.
		if _, err := c.runtime(finishCtx, "paper-control", "finish-worker", raw, "--db", "/var/lib/aiql/runtime.sqlite3", "--input-stdin"); err != nil {
			out.Status, out.Reason = "failed", "worker_receipt_failed"
			resultErr = fail("decision_finish_failed")
		}
		out.ObservedAt = c.now()
	}()
	out.Status = "failed"
	remaining := work.DeadlineAt.Sub(c.now())
	if remaining <= 0 {
		terminalReason = "deadline"
		out.Reason = "deadline"
		return out, fail("decision_deadline")
	}
	workerCtx, cancel := context.WithTimeout(ctx, remaining)
	defer cancel()
	guard := func() error {
		err := c.decisionGuard(workerCtx, p.Binding, phase, work)
		if err != nil {
			terminalReason = "worker_interrupted"
			out.Reason = safeReason(err, "worker_interrupted")
		}
		return err
	}
	if err = guard(); err != nil {
		return out, err
	}
	if phase == "intraday" {
		restored, err := c.restoreDecision(workerCtx, work.TradingDate, "premarket")
		if err != nil || !restored {
			terminalReason = "input_unavailable"
			out.Reason = "premarket_unavailable"
			return out, fail("decision_premarket_unavailable")
		}
	}
	restored, err := c.restoreDecision(workerCtx, work.TradingDate, phase)
	if err != nil {
		out.Reason = "restore_failed"
		return out, err
	}
	succeed := func(reason string) {
		terminalStatus, terminalReason, terminalExit = "succeeded", "decision_accepted", 0
		out.Status, out.Reason = "decision_accepted", reason
		if phase == "premarket" {
			result, err := c.cfg.Runner.Run(workerCtx, Command{Name: "systemctl", Args: []string{"start", "--no-block", "aiql-agent-paper-regime-shadow.service"}, Timeout: 3 * time.Second})
			if err != nil || result.ExitCode != 0 {
				c.recovery.emit("decision.regime_shadow", "shadow_dispatch_failed", result.ExitCode, nil)
			}
		}
	}
	if restored {
		succeed("canonical_replay")
		return out, nil
	}
	inbox := filepath.Join(c.cfg.Root, "paper", "workspace", "automation", "agent-paper-inbox")
	if err = guard(); err != nil {
		return out, err
	}
	if _, err = c.capability(workerCtx, "prepare-input", work.DeadlineAt.Sub(c.now()), phase, decisionContextPath, inbox); err != nil {
		terminalReason = "capture_failed"
		out.Reason = "capture_failed"
		return out, fail("decision_capture_failed")
	}
	inputPath := filepath.Join(inbox, work.TradingDate, phase+".input.json")
	input, err := decisionInput(inputPath, phase, work.TradingDate, p.Binding, c.now())
	if err != nil {
		terminalReason = "input_unavailable"
		out.Reason = "input_unavailable"
		return out, fail("decision_input_unavailable")
	}
	private, owned, err := c.decisionDirectory(inbox, work.TradingDate, phase, invocation)
	if err != nil {
		return out, err
	}
	defer func() {
		if err := cleanDecisionDirectory(private, owned); err != nil {
			terminalStatus, terminalReason, terminalExit = "failed", "worker_failed", 1
			out.Status, out.Reason = "failed", "private_cleanup_failed"
			resultErr = fail("decision_cleanup_failed")
		}
	}()
	premarket := filepath.Join(inbox, work.TradingDate, "premarket.json")
	attempt := 0
	runModel := func(mode, reason string) (string, error) {
		if err := guard(); err != nil {
			return "", err
		}
		attempt++
		outputRoot := filepath.Join(private, mode+"-"+strconv.Itoa(attempt))
		args := []string{phase, mode, inputPath, outputRoot, premarket, c.recovery.contextPath}
		if reason != "" {
			args = append(args, reason)
		}
		_, err := c.capability(workerCtx, "run-model", 8*time.Minute, args...)
		step := StepResult{Kind: "model", Status: "succeeded", Reason: mode, Session: "day", TradingDate: work.TradingDate}
		if err != nil {
			step.Status = "failed"
		}
		out.Steps = append(out.Steps, step)
		if err != nil {
			if modelCleanupFailure(err) {
				return "", err
			}
			return "", fail("decision_model_failed")
		}
		proposal := filepath.Join(outputRoot, "paper-decision.json")
		if raw, err := readBounded(proposal, 32*1024); err != nil || len(raw) == 0 {
			return "", fail("decision_model_output_invalid")
		}
		return proposal, nil
	}
	proposal, mode, fallbackReason := "", "runtime", "chooser_unavailable"
	if input.CashOnlyReason != "" || input.Selection.IsCash() {
		mode = "fallback"
		fallbackReason = "input_unavailable"
	} else {
		for i := 0; i < 2; i++ {
			proposal, err = runModel("runtime", "")
			if err == nil {
				break
			}
			if modelCleanupFailure(err) {
				out.Reason = "model_cleanup_failed"
				return out, err
			}
			if err = guard(); err != nil {
				return out, err
			}
			if i == 0 {
				if err = c.decisionSleep(workerCtx, 15*time.Second); err != nil {
					out.Reason = "worker_interrupted"
					terminalReason = "worker_interrupted"
					return out, fail("decision_interrupted")
				}
			}
		}
		if proposal == "" {
			mode = "fallback"
		}
	}
	if mode == "fallback" {
		proposal, err = runModel("fallback", fallbackReason)
		if err != nil {
			terminalReason = "chooser_unavailable"
			out.Reason = "fallback_failed"
			return out, err
		}
	}
	accept := func(proposal string) error {
		if err := guard(); err != nil {
			return err
		}
		relative, err := filepath.Rel(filepath.Join(c.cfg.Root, "paper"), proposal)
		if err != nil || strings.HasPrefix(relative, "..") || filepath.IsAbs(relative) {
			return fail("decision_proposal_path_invalid")
		}
		containerProposal := filepath.ToSlash(filepath.Join("/opt/aiql", relative))
		args := []string{"--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3", "--task-context", decisionContextPath, "--input-snapshot", "/opt/aiql/workspace/automation/agent-paper-inbox/" + work.TradingDate + "/" + phase + ".input.json", "--proposal", containerProposal}
		if phase == "intraday" {
			args = append(args, "--premarket-decision", "/opt/aiql/workspace/automation/agent-paper-inbox/"+work.TradingDate+"/premarket.json")
		}
		result, err := c.runtime(workerCtx, "paper-day", "accept-selection", nil, args...)
		if err != nil {
			return err
		}
		var response struct {
			Status     string `json:"status"`
			LiveEffect string `json:"live_effect"`
			Receipt    struct {
				TradingDate string `json:"trading_date"`
				Phase       string `json:"phase"`
				ReleaseID   string `json:"operational_release_id"`
				Simulation  bool   `json:"simulation"`
				LiveEffect  string `json:"live_effect"`
			} `json:"receipt"`
		}
		if DecodeLastObject(result.Stdout, &response) != nil || response.Status != "accepted" || response.LiveEffect != "none" || response.Receipt.TradingDate != work.TradingDate || response.Receipt.Phase != phase || response.Receipt.ReleaseID != p.Binding.ReleaseID || !response.Receipt.Simulation || response.Receipt.LiveEffect != "none" {
			return fail("decision_acceptance_invalid")
		}
		return nil
	}
	if err = accept(proposal); err != nil {
		if err = guard(); err != nil {
			return out, err
		}
		// A lost response may follow a durable acceptance. Restore it before
		// considering the one permitted selection_rejected fallback.
		if restored, restoreErr := c.restoreDecision(workerCtx, work.TradingDate, phase); restoreErr != nil {
			return out, restoreErr
		} else if restored {
			succeed("canonical_replay")
			return out, nil
		}
		proposal, err = runModel("fallback", "selection_rejected")
		if err != nil {
			terminalReason = "selection_rejected"
			out.Reason = "fallback_failed"
			return out, err
		}
		if err = accept(proposal); err != nil {
			if err = guard(); err != nil {
				return out, err
			}
			if restored, restoreErr := c.restoreDecision(workerCtx, work.TradingDate, phase); restoreErr == nil && restored {
				succeed("canonical_replay")
				return out, nil
			}
			terminalReason = "selection_rejected"
			out.Reason = "selection_rejected"
			return out, fail("decision_selection_rejected")
		}
		mode, fallbackReason = "fallback", "selection_rejected"
	}
	reason := mode
	if mode == "fallback" {
		reason = fallbackReason
	}
	if input.Selection.IsCash() {
		reason = "owner_cash"
	}
	succeed(reason)
	return out, nil
}
