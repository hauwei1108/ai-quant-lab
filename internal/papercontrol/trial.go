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
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

const trialContextName = "qualified-single-day-paper-trial-runtime-context.json"
const trialContextContainer = "/var/lib/aiql/" + trialContextName
const trialInboxName = "qualified-paper-trial-inbox"

type trialScope struct {
	context     agentpaper.TrialRuntimeContext
	sha         string
	plan        paperday.Plan
	planSHA     string
	host, inbox string
}

func (c *Controller) trialContextPaths() []string {
	mirror := c.cfg.Configuration["runtime_state_dir"]
	if mirror == "" {
		mirror = "/var/lib/aiql"
	}
	host := filepath.Join(c.cfg.Root, "paper", "runtime", trialContextName)
	other := filepath.Join(mirror, trialContextName)
	if filepath.Clean(other) == filepath.Clean(host) {
		return []string{host}
	}
	return []string{host, other}
}

func decodeTrialHeader(raw []byte) (agentpaper.TrialRuntimeContext, error) {
	var value agentpaper.TrialRuntimeContext
	d := json.NewDecoder(bytes.NewReader(raw))
	d.DisallowUnknownFields()
	var trailing any
	if d.Decode(&value) != nil || d.Decode(&trailing) != io.EOF || value.SchemaVersion != 1 || value.ContextID != "qualified-single-day-paper-trial" || value.Version != "1.0.0" || value.Mode != "paper" || value.Status != "active" || value.Product != "TMF" || value.ExecutionSession != "day" || value.MaximumTotalContracts != 1 || value.MaximumPlannedLossTWD <= 0 || value.MaximumPlannedLossTWD > 6000 || !value.Simulation || value.LiveEffect != "none" || value.AutomationInitialState != "PAUSED" || !recoveryID.MatchString(value.OperationalReleaseID) || !recoveryDate.MatchString(value.TrialDate) || !recoveryImage.MatchString(value.ExactImageDigest) || value.NotBefore.IsZero() || !value.NotBefore.Before(value.ExpiresAt) {
		return value, fail("trial_context_invalid")
	}
	if _, err := time.Parse(time.DateOnly, value.TrialDate); err != nil {
		return value, fail("trial_context_invalid")
	}
	return value, nil
}

func (c *Controller) trialScope() (trialScope, error) {
	paths := c.trialContextPaths()
	raw, err := readBounded(paths[0], 32*1024)
	if err != nil {
		return trialScope{}, fail("trial_context_unavailable")
	}
	value, err := decodeTrialHeader(raw)
	if err != nil {
		return trialScope{}, err
	}
	for _, path := range paths[1:] {
		other, err := readBounded(path, 32*1024)
		if err != nil || !bytes.Equal(raw, other) {
			return trialScope{}, fail("trial_context_mirror_mismatch")
		}
	}
	scope := trialScope{context: value, sha: recoveryHash(raw), host: paths[0], inbox: filepath.Join(c.cfg.Root, "paper/workspace/automation", trialInboxName)}
	return scope, nil
}

func (c *Controller) loadTrialPlan(scope *trialScope) error {
	path := c.cfg.Configuration["trial_plan_path"]
	if path == "" {
		path = InstalledTrialPlan
	}
	raw, err := readBounded(path, 128*1024)
	if err != nil {
		return fail("trial_plan_unavailable")
	}
	scope.plan, scope.planSHA, err = paperday.DecodePlan(raw, true)
	if err != nil {
		return fail("trial_plan_invalid")
	}
	return nil
}

func (scope trialScope) binding() Binding {
	return Binding{ReleaseID: scope.context.OperationalReleaseID, ContextSHA256: scope.sha, ImageDigest: scope.context.ExactImageDigest}
}
func (c *Controller) trialTime(scope trialScope) string {
	if c.now().Before(scope.context.NotBefore) {
		return "trial_not_before"
	}
	if !c.now().Before(scope.context.ExpiresAt) || c.now().Format(time.DateOnly) != scope.context.TrialDate {
		return "trial_expired"
	}
	return ""
}

func (c *Controller) trialHealthy(ctx context.Context, scope trialScope) error {
	raw, err := readBounded(filepath.Join(c.cfg.Root, "deployments/paper.current"), 4096)
	if err != nil || strings.TrimSpace(string(raw)) != scope.context.ExactImageDigest {
		return fail("trial_image_changed")
	}
	for _, probe := range []struct{ target, format, want string }{
		{c.cfg.Paper, "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}|{{.Config.Image}}", "running|healthy|" + scope.context.ExactImageDigest},
		{"aiql-live", "{{.State.Status}}", ""},
	} {
		result, err := c.cfg.Runner.Run(ctx, Command{Name: "docker", Args: []string{"inspect", "--format", probe.format, probe.target}, Timeout: 5 * time.Second})
		actual := strings.TrimSpace(string(result.Stdout))
		if err != nil || result.ExitCode != 0 || probe.want != "" && actual != probe.want || probe.want == "" && actual != "created" && actual != "exited" {
			return fail("trial_runtime_isolation_unverified")
		}
	}
	return nil
}

func (c *Controller) trialRuntimePlan(ctx context.Context, scope trialScope, phase string) (string, error) {
	result, err := c.runtime(ctx, "paper-day", "plan", nil, "--environment", "paper", "--repository-root", "/opt/aiql", "--task-context", trialContextContainer, "--phase", phase)
	if err != nil {
		return "", err
	}
	var response struct {
		Status      string `json:"status"`
		PlanSHA     string `json:"plan_sha256"`
		Market      string `json:"market"`
		TradingDate string `json:"trading_date"`
		Simulation  *bool  `json:"simulation"`
		LiveEffect  string `json:"live_effect"`
	}
	if DecodeLastObject(result.Stdout, &response) != nil || response.PlanSHA != scope.planSHA || response.Simulation == nil || !*response.Simulation || response.LiveEffect != "none" {
		return "", fail("trial_plan_binding_changed")
	}
	if phase == "trading-day" {
		if response.Status != "planned" || response.TradingDate != scope.context.TrialDate || response.Market != "open" && response.Market != "closed" {
			return "", fail("trial_calendar_unknown")
		}
		return response.Market, nil
	}
	if response.Status != "due" {
		return "", fail("trial_not_due")
	}
	return "open", nil
}

func (c *Controller) trialGuard(ctx context.Context, scope trialScope, phase string, deadline time.Time) error {
	if ctx.Err() != nil {
		return fail("trial_interrupted")
	}
	if !c.now().Before(deadline) {
		return fail("trial_deadline")
	}
	if recoveryExists(c.recovery.gate) {
		return fail("recovery_gate_present")
	}
	if recoveryExists(c.recovery.evidenceInvalidPath()) {
		return fail("runtime_evidence_invalid")
	}
	current, err := c.trialScope()
	if err != nil || current.sha != scope.sha || c.trialTime(current) != "" {
		return fail("trial_context_changed")
	}
	if err = c.trialHealthy(ctx, scope); err != nil {
		return err
	}
	_, err = c.trialRuntimePlan(ctx, scope, phase)
	return err
}

func trialContainerFile(hostRoot, path string) (string, error) {
	rel, err := filepath.Rel(filepath.Join(hostRoot, "paper"), path)
	if err != nil || filepath.IsAbs(rel) || strings.HasPrefix(rel, "..") {
		return "", fail("trial_artifact_path_invalid")
	}
	return filepath.ToSlash(filepath.Join("/opt/aiql", rel)), nil
}

func (c *Controller) acceptTrialDecision(ctx context.Context, scope trialScope, phase, path string) ([]byte, error) {
	raw, err := readBounded(path, 32*1024)
	if err != nil {
		return nil, err
	}
	inside, err := trialContainerFile(c.cfg.Root, path)
	if err != nil {
		return nil, err
	}
	inputHost := filepath.Join(scope.inbox, scope.context.TrialDate, phase+".input.json")
	input, err := readBounded(inputHost, 128*1024)
	if err != nil {
		return nil, err
	}
	prefix := "/opt/aiql/workspace/automation/" + trialInboxName + "/" + scope.context.TrialDate + "/"
	args := []string{"--environment", "paper", "--db", "/var/lib/aiql/runtime.sqlite3", "--repository-root", "/opt/aiql", "--task-context", trialContextContainer, "--decision", inside, "--input-snapshot", prefix + phase + ".input.json", "--require-runtime-image"}
	if phase == "intraday" {
		args = append(args, "--premarket-decision", prefix+"premarket.json")
	}
	result, err := c.runtime(ctx, "paper-day", "accept-decision", nil, args...)
	if err != nil {
		return nil, err
	}
	var response struct {
		Status     string                   `json:"status"`
		Receipt    paperday.DecisionReceipt `json:"receipt"`
		PlanSHA    string                   `json:"plan_sha256"`
		Simulation bool                     `json:"simulation"`
		LiveEffect string                   `json:"live_effect"`
	}
	validAction := false
	if DecodeLastObject(result.Stdout, &response) == nil {
		validAction = phase == "premarket" && (response.Receipt.Action == agentpaper.ActionEnter || response.Receipt.Action == agentpaper.ActionCash) || phase == "intraday" && (response.Receipt.Action == agentpaper.ActionHold || response.Receipt.Action == agentpaper.ActionFlatten)
	}
	if !validAction || response.Status != "accepted" || !response.Simulation || response.LiveEffect != "none" || response.PlanSHA != scope.planSHA || response.Receipt.TradingDate != scope.context.TrialDate || string(response.Receipt.Phase) != phase || response.Receipt.OperationalReleaseID != scope.context.OperationalReleaseID || response.Receipt.DecisionSHA256 != recoveryHash(raw) || response.Receipt.InputSHA256 != recoveryHash(input) || !response.Receipt.Simulation || response.Receipt.LiveEffect != "none" {
		return nil, fail("trial_acceptance_invalid")
	}
	return raw, nil
}

func (c *Controller) publishTrialDecision(path string, raw []byte) error {
	if current, err := readBounded(path, 32*1024); err == nil {
		if bytes.Equal(current, raw) {
			return nil
		}
		return fail("trial_decision_conflict")
	}
	file, err := os.CreateTemp(filepath.Dir(path), ".trial-decision-*")
	if err != nil {
		return fail("trial_decision_publish_failed")
	}
	temporary := file.Name()
	defer os.Remove(temporary)
	if _, err = file.Write(raw); err == nil {
		err = file.Sync()
	}
	closeErr := file.Close()
	if err != nil || closeErr != nil {
		return fail("trial_decision_publish_failed")
	}
	if err = os.Chmod(temporary, 0440); err != nil {
		return fail("trial_decision_publish_failed")
	}
	if c.cfg.ShareFile != nil {
		if err = c.cfg.ShareFile(temporary); err != nil {
			return fail("trial_decision_publish_failed")
		}
	}
	if err = os.Link(temporary, path); err != nil {
		return fail("trial_decision_conflict")
	}
	return nil
}

// TrialDecide keeps the retained fixed-strategy trial on its own Context,
// inbox, phase lock and immutable decision. It never claims a Portfolio worker.
func (c *Controller) TrialDecide(ctx context.Context, phase string) (out Outcome, resultErr error) {
	if c == nil || ctx == nil || phase != "premarket" && phase != "intraday" {
		return out, fail("trial_arguments_invalid")
	}
	out = c.outcome("trial-decide-"+phase, "failed", "", Binding{})
	scope, err := c.trialScope()
	if err != nil {
		return out, err
	}
	out.Binding = scope.binding()
	out.TradingDate, out.Session = scope.context.TrialDate, "day"
	if reason := c.trialTime(scope); reason != "" {
		out.Status, out.Reason = "skipped", reason
		return out, nil
	}
	if err = c.loadTrialPlan(&scope); err != nil {
		return out, err
	}
	action := paperday.ActionPremarketDecision
	if phase == "intraday" {
		action = paperday.ActionIntradayDecision
	}
	directive, err := scope.plan.Resolve(action, c.now())
	if err != nil {
		out.Status, out.Reason = "skipped", "not_due"
		if !directive.DeadlineAt.IsZero() && !c.now().Before(directive.DeadlineAt) {
			out.Reason = "deadline"
		}
		return out, nil
	}
	if recoveryExists(c.recovery.gate) {
		out.Status, out.Reason = "deferred_control", "recovery_gate_present"
		return out, nil
	}
	unlock, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "trial-decision-"+phase+".lock"), 10*time.Second)
	if err != nil {
		return out, err
	}
	defer unlock()
	remaining := directive.DeadlineAt.Sub(c.now())
	if remaining <= 0 {
		out.Status, out.Reason = "skipped", "deadline"
		return out, nil
	}
	workerCtx, cancel := context.WithTimeout(ctx, remaining)
	defer cancel()
	if err = c.trialGuard(workerCtx, scope, phase, directive.DeadlineAt); err != nil {
		return out, err
	}
	market, err := c.trialRuntimePlan(workerCtx, scope, "trading-day")
	if err != nil {
		return out, err
	}
	if market == "closed" {
		out.Status, out.Reason = "skipped", "market_closed"
		return out, nil
	}
	target := filepath.Join(scope.inbox, scope.context.TrialDate, phase+".json")
	if recoveryExists(target) {
		if _, err = c.acceptTrialDecision(workerCtx, scope, phase, target); err != nil {
			return out, err
		}
		out.Status, out.Reason = "decision_ready", "existing_decision"
		return out, nil
	}
	if _, err = c.capability(workerCtx, "prepare-input", directive.DeadlineAt.Sub(c.now()), phase, trialContextContainer, scope.inbox); err != nil {
		return out, fail("trial_capture_failed")
	}
	inputPath := filepath.Join(scope.inbox, scope.context.TrialDate, phase+".input.json")
	inputRaw, err := readBounded(inputPath, 128*1024)
	if err != nil {
		return out, fail("trial_input_invalid")
	}
	var input agentpaper.InputSnapshot
	decoder := json.NewDecoder(bytes.NewReader(inputRaw))
	decoder.DisallowUnknownFields()
	var trailing any
	if decoder.Decode(&input) != nil || decoder.Decode(&trailing) != io.EOF || input.SchemaVersion != 2 || string(input.Phase) != phase || input.TradingDate != scope.context.TrialDate || input.TaskContextSHA256 != scope.sha || input.OperationalReleaseID != scope.context.OperationalReleaseID || input.ExactImageDigest != scope.context.ExactImageDigest || !input.Simulation || input.LiveEffect != "none" || !input.Position.Verified || input.IssuedAt.After(c.now()) || !c.now().Before(input.ExpiresAt) {
		return out, fail("trial_input_invalid")
	}
	invocation := c.cfg.Configuration["INVOCATION_ID"]
	if !controlInvocation(invocation) {
		return out, fail("trial_invocation_invalid")
	}
	private, owner, err := c.decisionDirectory(scope.inbox, scope.context.TrialDate, phase, invocation)
	if err != nil {
		return out, err
	}
	defer func() {
		if err := cleanDecisionDirectory(private, owner); err != nil {
			out.Status, out.Reason = "failed", "private_cleanup_failed"
			resultErr = fail("trial_cleanup_failed")
		}
	}()
	premarket := filepath.Join(scope.inbox, scope.context.TrialDate, "premarket.json")
	model := func(mode string, attempt int) (string, error) {
		if err := c.trialGuard(workerCtx, scope, phase, directive.DeadlineAt); err != nil {
			return "", err
		}
		output := filepath.Join(private, mode+"-"+strconv.Itoa(attempt))
		_, err := c.capability(workerCtx, "run-model", 8*time.Minute, phase, mode, inputPath, output, premarket, scope.host)
		if err != nil {
			return "", err
		}
		return filepath.Join(output, "paper-decision.json"), nil
	}
	proposal, mode := "", "codex"
	for attempt := 1; attempt <= 2; attempt++ {
		proposal, err = model("codex", attempt)
		if err == nil {
			break
		}
		if modelCleanupFailure(err) {
			return out, err
		}
		if err = c.trialGuard(workerCtx, scope, phase, directive.DeadlineAt); err != nil {
			return out, err
		}
		if attempt == 1 {
			if err = c.decisionSleep(workerCtx, 15*time.Second); err != nil {
				return out, fail("trial_interrupted")
			}
		}
	}
	if proposal == "" {
		mode = "fallback"
		proposal, err = model(mode, 1)
		if err != nil {
			out.Reason = "fallback_failed"
			return out, err
		}
	}
	if err = c.trialGuard(workerCtx, scope, phase, directive.DeadlineAt); err != nil {
		return out, err
	}
	raw, err := c.acceptTrialDecision(workerCtx, scope, phase, proposal)
	if err != nil {
		return out, err
	}
	if err = c.trialGuard(workerCtx, scope, phase, directive.DeadlineAt); err != nil {
		return out, err
	}
	if err = c.publishTrialDecision(target, raw); err != nil {
		return out, err
	}
	out.Status, out.Reason = "decision_ready", mode
	return out, nil
}
