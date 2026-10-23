package papercontrol

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

type Outcome struct {
	Status               string       `json:"status"`
	Action               string       `json:"action"`
	Reason               string       `json:"reason,omitempty"`
	Binding              Binding      `json:"binding"`
	TradingDate          string       `json:"trading_date,omitempty"`
	Session              string       `json:"session,omitempty"`
	ObservedAt           time.Time    `json:"observed_at"`
	Simulation           bool         `json:"simulation"`
	TransactionAuthority bool         `json:"transaction_authority"`
	LiveEffect           string       `json:"live_effect"`
	Steps                []StepResult `json:"steps,omitempty"`
}

type StepResult struct {
	Kind        string `json:"kind"`
	Status      string `json:"status"`
	Reason      string `json:"reason,omitempty"`
	Session     string `json:"session,omitempty"`
	TradingDate string `json:"trading_date,omitempty"`
}

type planResponse struct {
	Status               string                   `json:"status"`
	Binding              Binding                  `json:"binding"`
	Plan                 paperday.Plan            `json:"plan"`
	Work                 []paperday.PortfolioWork `json:"work"`
	Timers               []paperday.TimerSpec     `json:"timers"`
	ObservedAt           time.Time                `json:"observed_at"`
	TransactionAuthority bool                     `json:"transaction_authority"`
	LiveEffect           string                   `json:"live_effect"`
}

// Controller is instantiated once per short-lived Host invocation. It is the
// only normal Paper workflow owner; adapters expose individual capabilities.
type Controller struct {
	cfg      Config
	recovery *Recovery
	// commandLost records that a container command of the current capability
	// ended without a result (killed, timed out, runner failure): its work may
	// still be running inside the container, so the capability's outcome is
	// unknown rather than a known failure.
	commandLost bool
}

func NewController(cfg Config) (*Controller, error) {
	if cfg.Now == nil {
		cfg.Now = time.Now
	}
	if cfg.Paper == "" {
		cfg.Paper = "aiql-operational"
	}
	if cfg.HostControl == "" {
		cfg.HostControl = "/usr/local/bin/aiql-host"
	}
	r, err := NewRecovery(cfg)
	if err != nil {
		return nil, err
	}
	cfg.Tools = r.cfg.Tools
	return &Controller{cfg: cfg, recovery: r}, nil
}

func (c *Controller) now() time.Time { return c.cfg.Now().In(paperday.Taipei()) }
func (c *Controller) outcome(action, status, reason string, binding Binding) Outcome {
	return Outcome{Action: action, Status: status, Reason: reason, Binding: binding, ObservedAt: c.now(), Simulation: true, LiveEffect: "none"}
}

func (c *Controller) programPath() (string, error) {
	raw, err := recoveryRead(c.recovery.contextPath, 128*1024)
	if err != nil {
		return "", fail("portfolio_context_unavailable")
	}
	value, err := recoveryJSON(raw)
	release := recoveryString(value, "operational_release_id")
	if err != nil || !recoveryID.MatchString(release) || release == "." || release == ".." {
		return "", fail("portfolio_context_invalid")
	}
	c.recovery.program = "/opt/aiql/workspace/automation/runtime-control/contexts/" + release + "-portfolio-program.json"
	return c.recovery.program, nil
}

func (c *Controller) control(ctx context.Context, action string, input []byte, extra ...string) (CommandResult, error) {
	program, err := c.programPath()
	if err != nil {
		return CommandResult{}, err
	}
	args := []string{"exec", c.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-control", action, "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3", "--task-context", program, "--daily-context", "/var/lib/aiql/agent-paper-runtime-context.json"}
	if input != nil {
		args = append([]string{"exec", "-i"}, args[1:]...)
		args = append(args, "--input-stdin")
	}
	args = append(args, extra...)
	result, err := c.cfg.Runner.Run(ctx, Command{Name: "docker", Args: args, Input: input, Timeout: 15 * time.Second})
	if err != nil {
		return result, fail("control_runtime_unavailable")
	}
	if result.ExitCode != 0 {
		return result, fail("control_runtime_rejected")
	}
	return result, nil
}

func (c *Controller) plan(ctx context.Context) (planResponse, error) {
	result, err := c.control(ctx, "plan", nil)
	if err != nil {
		return planResponse{}, err
	}
	var value planResponse
	if DecodeLastObject(result.Stdout, &value) != nil || value.Status != "observed" || value.LiveEffect != "none" || value.TransactionAuthority || value.Plan.Validate() != nil || value.ObservedAt.IsZero() || value.ObservedAt.After(c.now().Add(2*time.Second)) || c.now().Sub(value.ObservedAt) > 15*time.Second || !recoverySHA.MatchString(value.Binding.ContextSHA256) || !recoverySHA.MatchString(value.Binding.ProgramSHA256) || !recoveryImage.MatchString(value.Binding.ImageDigest) {
		return planResponse{}, fail("control_plan_invalid")
	}
	return value, nil
}

func (c *Controller) deferred(ctx context.Context, b Binding) (bool, error) {
	if !recoveryExists(c.recovery.gate) {
		return false, nil
	}
	gate, err := c.recovery.existingIntent(recoveryObject{"release_id": b.ReleaseID, "context_sha256": b.ContextSHA256, "program_sha256": b.ProgramSHA256, "image_digest": b.ImageDigest})
	if err != nil || gate == nil {
		return true, fail("recovery_gate_present")
	}
	invocation := c.cfg.Configuration["INVOCATION_ID"]
	if !controlInvocation(invocation) {
		return true, fail("control_invocation_unavailable")
	}
	stamp, ok := recoveryInt(gate["owned_stamp_ns"])
	if !ok {
		return true, fail("recovery_gate_present")
	}
	receipt := opsruntime.DeferredControlWake{Status: "deferred_control", Binding: b, GateNonce: recoveryString(gate, "nonce"), GateStampNS: stamp, InvocationID: invocation, ObservedAt: c.now(), LiveEffect: "none"}
	raw, _ := json.Marshal(receipt)
	_, err = c.control(ctx, "record-deferred-wake", raw)
	return true, err
}

func controlInvocation(value string) bool {
	if len(value) != 32 {
		return false
	}
	for _, r := range value {
		if !(r >= '0' && r <= '9' || r >= 'a' && r <= 'f') {
			return false
		}
	}
	return true
}

func (c *Controller) worker(ctx context.Context, b Binding, day, phase string) (opsruntime.PaperWorkerReceipt, bool, error) {
	result, err := c.control(ctx, "worker", nil, "--release-id", b.ReleaseID, "--trading-date", day, "--phase", phase)
	if err != nil {
		return opsruntime.PaperWorkerReceipt{}, false, err
	}
	var value struct {
		Status  string                        `json:"status"`
		Found   bool                          `json:"found"`
		Receipt opsruntime.PaperWorkerReceipt `json:"receipt"`
	}
	if DecodeLastObject(result.Stdout, &value) != nil || value.Status != "observed" {
		return value.Receipt, false, fail("control_worker_response_invalid")
	}
	if value.Found && (value.Receipt.ReleaseID != b.ReleaseID || value.Receipt.ContextSHA256 != b.ContextSHA256 || value.Receipt.ProgramSHA256 != b.ProgramSHA256 || value.Receipt.ImageDigest != b.ImageDigest || value.Receipt.TradingDate != day || value.Receipt.Phase != phase) {
		return value.Receipt, false, fail("control_worker_binding_changed")
	}
	return value.Receipt, value.Found, nil
}

func (c *Controller) Tick(ctx context.Context) (Outcome, error) {
	p, err := c.plan(ctx)
	if err != nil {
		return Outcome{}, err
	}
	out := c.outcome("portfolio-tick", "tick_completed", "", p.Binding)
	if deferred, err := c.deferred(ctx, p.Binding); deferred || err != nil {
		out.Status, out.Reason = "deferred_control", "resume_in_progress"
		return out, err
	}
	for _, work := range p.Work {
		if !work.Independent {
			continue
		}
		phase := strings.TrimSuffix(work.Kind, "-decision")
		if phase != "premarket" && phase != "intraday" {
			return out, fail("control_plan_action_invalid")
		}
		_, found, err := c.worker(ctx, p.Binding, work.TradingDate, phase)
		if err != nil {
			return out, err
		}
		if found {
			out.Steps = append(out.Steps, StepResult{Kind: work.Kind, Status: "already_started", TradingDate: work.TradingDate, Session: work.Session})
			continue
		}
		result, err := c.cfg.Runner.Run(ctx, Command{Name: "systemctl", Args: []string{"start", "--no-block", "aiql-agent-paper-decision-" + phase + ".service"}, Timeout: 2 * time.Second})
		if err != nil || result.ExitCode != 0 {
			return out, fail("decision_worker_start_failed")
		}
		out.Steps = append(out.Steps, StepResult{Kind: work.Kind, Status: "dispatched", TradingDate: work.TradingDate, Session: work.Session})
	}
	unlock, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "portfolio-runtime.lock"), 10*time.Second)
	if err != nil {
		return out, err
	}
	defer unlock()
	// A long worker or lock wait cannot make the original entry minute valid.
	p, err = c.plan(ctx)
	if err != nil {
		return out, err
	}
	if p.Binding != out.Binding {
		return out, fail("portfolio_binding_changed")
	}
	if recoveryExists(c.recovery.gate) {
		return out, fail("recovery_gate_present")
	}
	completed := map[string]bool{}
	var anchor *paperday.PortfolioWork
	for _, work := range p.Work {
		if work.Independent {
			continue
		}
		copy := work
		anchor = &copy
		step, err := c.runWork(ctx, work, p.Binding)
		out.Steps = append(out.Steps, step)
		if err != nil {
			return out, err
		}
		completed[workIdentity(work)] = true
	}
	// A successful operation can outlive the next timer minute. Preserve the
	// original session's due reductions/EOD, never catch up a missed entry or
	// substitute another session. A failed operation returns above unchanged.
	if anchor != nil && anchor.Kind != "finalize" {
		for attempt := 0; attempt < 3; attempt++ {
			next, err := c.plan(ctx)
			if err != nil {
				return out, err
			}
			if next.Binding != out.Binding {
				return out, fail("portfolio_binding_changed")
			}
			ran := false
			for _, work := range next.Work {
				if work.Independent || work.Session != anchor.Session || work.TradingDate != anchor.TradingDate || (work.Kind != "close" && work.Kind != "finalize") || completed[workIdentity(work)] {
					continue
				}
				step, err := c.runWork(ctx, work, next.Binding)
				out.Steps = append(out.Steps, step)
				if err != nil {
					return out, err
				}
				completed[workIdentity(work)] = true
				ran = true
				if work.Kind == "finalize" {
					return out, nil
				}
			}
			if !ran {
				break
			}
		}
	}
	return out, nil
}

func workIdentity(work paperday.PortfolioWork) string {
	return work.Kind + "/" + work.Session + "/" + work.TradingDate + "/" + work.CloseReason + "/" + work.ScheduledAt.Format(time.RFC3339Nano)
}

func (c *Controller) capability(ctx context.Context, name string, timeout time.Duration, args ...string) (CommandResult, error) {
	if name == "run-model" {
		return c.runModelCapability(ctx, timeout, args...)
	}
	allowed := map[string]bool{"prepare-input": true, "run-model": true, "night-signal": true, "prepare-candidate": true, "rehearse-selector": true, "rehearse-offsession": true, "rehearse-night": true, "rehearse-batch": true, "rehearse-portfolio": true}
	if !allowed[name] {
		return CommandResult{}, fail("capability_not_registered")
	}
	if hostCapabilities[name] {
		return c.goCapability(ctx, name, timeout, args)
	}
	result, err := c.cfg.Runner.Run(ctx, Command{Name: c.cfg.Tools, Args: append([]string{name}, args...), Timeout: timeout, Env: c.adapterEnvironment()})
	if err != nil {
		return result, fail("capability_unavailable")
	}
	if result.ExitCode != 0 {
		return result, fail("capability_failed")
	}
	return result, nil
}

// goCapability runs one Go-owned capability under the caller's time bound. A
// capability's own public failure is returned as is; a bound that ran out is
// the one failure the caller cannot attribute to the capability.
func (c *Controller) goCapability(ctx context.Context, name string, timeout time.Duration, args []string) (CommandResult, error) {
	if timeout <= 0 {
		return CommandResult{ExitCode: 1}, fail("capability_failed")
	}
	bounded, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	c.commandLost = false
	result, err := hostCapability(c, bounded, name, args)
	if err != nil {
		if result.ExitCode == 0 {
			result.ExitCode = 1
		}
		if bounded.Err() != nil || c.commandLost {
			c.commandLost = true
			return result, fail("capability_unavailable")
		}
		var failure *Failure
		if errors.As(err, &failure) && publicCodePattern.MatchString(failure.Code) {
			return result, err
		}
		return result, fail("capability_failed")
	}
	if c.commandLost {
		// The capability finished, but one of its container commands never
		// reported: its work may still be running, so the result is not trusted.
		if result.ExitCode == 0 {
			result.ExitCode = 1
		}
		return result, fail("capability_unavailable")
	}
	return result, nil
}

func (c *Controller) adapterEnvironment() []string { return adapterEnvironment(c.cfg) }

// adapterEnvironment is the one Host configuration mapping every
// aiql-paper-tools invocation receives, whichever control path calls it.
func adapterEnvironment(cfg Config) []string {
	result := []string{"AIQL_PAPER_CONTAINER=" + cfg.Paper}
	for _, name := range []string{"PROJECT_NAME", "SECRETS_DIR"} {
		if value := cfg.Configuration[name]; value != "" {
			result = append(result, name+"="+value)
		}
	}
	return result
}

func (c *Controller) runtime(ctx context.Context, group, action string, input []byte, args ...string) (CommandResult, error) {
	command := []string{"exec", c.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", group, action}
	if input != nil {
		command = append([]string{"exec", "-i"}, command[1:]...)
	}
	command = append(command, args...)
	result, err := c.cfg.Runner.Run(ctx, Command{Name: "docker", Args: command, Input: input, Timeout: 170 * time.Second})
	if err != nil {
		return result, fail("portfolio_runtime_unavailable")
	}
	if result.ExitCode != 0 {
		c.recovery.emit("portfolio.runtime."+action, "portfolio_runtime_failed", result.ExitCode, nil)
		return result, fail("portfolio_runtime_failed")
	}
	return result, nil
}

func safeReason(err error, fallback string) string {
	var failure *Failure
	if errors.As(err, &failure) && failure.Code != "" {
		return failure.Code
	}
	return fallback
}

func (c *Controller) cleanSession(day, session string) error {
	if !recoveryDate.MatchString(day) {
		return fail("cleanup_date_invalid")
	}
	paths := []string{"paper/workspace/automation/portfolio-signals/" + day + "-night.json"}
	if session == "day" {
		paths = []string{"paper/workspace/automation/agent-paper-inbox/" + day, "agent-paper-decisions/" + day}
	}
	for _, relative := range paths {
		path := filepath.Join(c.cfg.Root, filepath.FromSlash(relative))
		if _, err := os.Lstat(path); os.IsNotExist(err) {
			continue
		}
		resolved, err := filepath.EvalSymlinks(path)
		if err != nil {
			return fail("cleanup_path_invalid")
		}
		root, err := filepath.Abs(c.cfg.Root)
		if err != nil || !strings.HasPrefix(resolved, root+string(filepath.Separator)) {
			return fail("cleanup_path_invalid")
		}
		if err = os.RemoveAll(path); err != nil {
			return fail("cleanup_failed")
		}
	}
	return nil
}
