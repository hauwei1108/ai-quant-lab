package papercontrol

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

type trialTestLocks struct{ held, external map[string]int }

func (l *trialTestLocks) Lock(_ context.Context, path string, _ time.Duration) (Unlock, error) {
	if l.external[path] > 0 {
		return nil, fail("lock_busy")
	}
	l.held[path]++
	return func() error { l.held[path]--; return nil }, nil
}

type trialFixture struct {
	t                                                                                         *testing.T
	c                                                                                         *Controller
	now                                                                                       time.Time
	header                                                                                    agentpaper.TrialRuntimeContext
	plan                                                                                      paperday.Plan
	planSHA                                                                                   string
	locks                                                                                     *trialTestLocks
	calls                                                                                     []Command
	models                                                                                    []string
	sleeps                                                                                    []time.Duration
	timers                                                                                    bool
	services                                                                                  map[string]string
	invocations                                                                               map[string]string
	jobs                                                                                      map[string]string
	modelFailures, accepts, safetyCalls, sessionCalls                                         int
	fallbackFailure, sessionFailure, safetyFailure, safetyUnknown, planMismatch, marketClosed bool
	sessionTransport, sessionUnknown                                                          bool
	modelHook, pauseHook, identityHook                                                        func()
	sessionTimeout                                                                            time.Duration
}

func newTrialFixture(t *testing.T) *trialFixture {
	t.Helper()
	adapterRoute(t)
	root := t.TempDir()
	source, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile(filepath.Join(source, "workspace/automation/definitions/qualified-single-day-paper-trial-day-plan-1.0.0.yaml"))
	if err != nil {
		t.Fatal(err)
	}
	plan, sha, err := paperday.DecodePlan(raw, true)
	if err != nil {
		t.Fatal(err)
	}
	f := &trialFixture{t: t, now: time.Date(2026, 10, 13, 8, 20, 0, 0, paperday.Taipei()), plan: plan, planSHA: sha, timers: true, services: map[string]string{}, invocations: map[string]string{}, jobs: map[string]string{}, locks: &trialTestLocks{held: map[string]int{}, external: map[string]int{}}}
	f.c, err = NewController(Config{Root: root, StateDir: filepath.Join(root, "host"), Runner: recoveryTestRunner(f.run), Locks: f.locks, Now: func() time.Time { return f.now }, Sleep: func(_ context.Context, d time.Duration) error {
		f.sleeps = append(f.sleeps, d)
		f.now = f.now.Add(d)
		return nil
	}, ShareFile: func(string) error { return nil }, Configuration: map[string]string{"INVOCATION_ID": strings.Repeat("a", 32), "runtime_state_dir": filepath.Join(root, "mirror"), "trial_plan_path": filepath.Join(root, "trial-plan.yaml")}})
	if err != nil {
		t.Fatal(err)
	}
	previousInstall := hostBrokerInstall
	hostBrokerInstall = func(ctx context.Context, cfg Config, image string) (map[string]any, error) {
		if !recoveryExists(f.c.recovery.gate) || image != recoveryTestImage {
			f.t.Fatal("safety setup lost Gate/image binding")
		}
		return map[string]any{}, nil
	}
	t.Cleanup(func() { hostBrokerInstall = previousInstall })
	f.write(filepath.Join(root, "trial-plan.yaml"), raw)
	f.write(filepath.Join(root, "deployments/paper.current"), []byte(recoveryTestImage))
	f.write(f.c.recovery.contextPath, []byte("normal Context must survive"))
	f.header = agentpaper.TrialRuntimeContext{SchemaVersion: 1, ContextID: "qualified-single-day-paper-trial", Version: "1.0.0", TaskID: "trial-task", Mode: "paper", Status: "active", Product: "TMF", ExecutionSession: "day", MaximumTotalContracts: 1, MaximumPlannedLossTWD: 6000, EligibleStrategyID: "trial-strategy", EligibleStrategyVersion: "1.0.0", EligibleStrategyStage: "experimental_paper", TrialDate: "2026-10-13", NotBefore: time.Date(2026, 10, 13, 8, 0, 0, 0, paperday.Taipei()), ExpiresAt: time.Date(2026, 10, 13, 15, 0, 0, 0, paperday.Taipei()), OperationalReleaseID: "trial-release", ExactImageDigest: recoveryTestImage, Simulation: true, LiveEffect: "none", AutomationInitialState: "PAUSED"}
	f.contexts()
	return f
}
func (f *trialFixture) write(path string, raw []byte) {
	f.t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		f.t.Fatal(err)
	}
	if err := os.WriteFile(path, raw, 0600); err != nil {
		f.t.Fatal(err)
	}
}
func (f *trialFixture) contexts() {
	for _, path := range f.c.trialContextPaths() {
		f.write(path, recoveryCanonical(f.header))
	}
}
func (f *trialFixture) inside(path string) string {
	return filepath.Join(f.c.cfg.Root, "paper", filepath.FromSlash(strings.TrimPrefix(path, "/opt/aiql/")))
}
func (f *trialFixture) input(phase string) {
	raw := recoveryCanonical(f.header)
	value := agentpaper.InputSnapshot{SchemaVersion: 2, TradingDate: f.header.TrialDate, Phase: agentpaper.Phase(phase), IssuedAt: f.now, ExpiresAt: f.now.Add(25 * time.Minute), OperationalReleaseID: f.header.OperationalReleaseID, ExactImageDigest: f.header.ExactImageDigest, TaskContextSHA256: recoveryHash(raw), Position: agentpaper.PaperPosition{Verified: true}, Simulation: true, LiveEffect: "none"}
	f.write(filepath.Join(f.c.cfg.Root, "paper/workspace/automation", trialInboxName, f.header.TrialDate, phase+".input.json"), recoveryCanonical(value))
}
func (f *trialFixture) decision(phase string) []byte {
	action := agentpaper.ActionCash
	if phase == "intraday" {
		action = agentpaper.ActionHold
	}
	return recoveryCanonical(agentpaper.Decision{SchemaVersion: 2, TradingDate: f.header.TrialDate, Phase: agentpaper.Phase(phase), Action: action, Rationale: "PRIVATE_TRIAL_TRACE", Simulation: true, LiveEffect: "none"})
}
func (f *trialFixture) run(ctx context.Context, command Command) (CommandResult, error) {
	f.calls = append(f.calls, command)
	if command.Name == "systemctl" {
		if len(command.Args) == 2 && command.Args[0] == "is-active" && command.Args[1] == "aiql-host-broker.service" {
			return CommandResult{Stdout: []byte("active")}, nil
		}
		if command.Args[0] == "disable" {
			for _, name := range command.Args[2:] {
				if !recoveryHas(recoveryTrialTimers, name) {
					f.t.Fatal("Trial changed normal timer", name)
				}
			}
			f.timers = false
			if f.pauseHook != nil {
				f.pauseHook()
			}
			return CommandResult{}, nil
		}
		if command.Args[0] != "show" {
			f.t.Fatal("unexpected systemd mutation", command.Args)
		}
		blocks := []string{}
		for _, name := range command.Args[1 : len(command.Args)-1] {
			state, file, job := "inactive", "disabled", "0"
			if strings.HasSuffix(name, ".timer") && f.timers {
				state, file = "active", "enabled"
			}
			if s := f.services[name]; s != "" {
				state = s
			}
			if s := f.jobs[name]; s != "" {
				job = s
			}
			blocks = append(blocks, fmt.Sprintf("Id=%s\nLoadState=loaded\nUnitFileState=%s\nActiveState=%s\nJob=%s\nInvocationID=%s", name, file, state, job, f.invocations[name]))
		}
		return CommandResult{Stdout: []byte(strings.Join(blocks, "\n\n"))}, nil
	}
	if command.Name == f.c.cfg.Tools {
		switch command.Args[0] {
		case "prepare-input":
			if command.Args[2] != trialContextContainer || !strings.HasSuffix(command.Args[3], trialInboxName) {
				f.t.Fatal("Trial input reused daily scope")
			}
			f.input(command.Args[1])
			return CommandResult{}, nil
		case "run-model":
			if f.locks.held[filepath.Join(f.c.cfg.StateDir, "portfolio-runtime.lock")] > 0 || f.locks.held[filepath.Join(f.c.cfg.StateDir, "agent-paper-safety.lock")] > 0 {
				f.t.Fatal("Trial model held Risk/Safety lock")
			}
			if _, ok := ctx.Deadline(); !ok {
				f.t.Fatal("Trial model has no deadline")
			}
			mode := command.Args[2]
			f.models = append(f.models, mode)
			if f.modelHook != nil {
				f.modelHook()
			}
			if mode == "codex" && f.modelFailures > 0 {
				f.modelFailures--
				return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_TRIAL_TRACE")}, nil
			}
			if mode == "fallback" && f.fallbackFailure {
				return CommandResult{ExitCode: 1}, nil
			}
			f.write(filepath.Join(command.Args[4], "paper-decision.json"), f.decision(command.Args[1]))
			return CommandResult{}, nil
		}
		f.t.Fatal("unexpected capability", command.Args)
	}
	if command.Name != "docker" {
		f.t.Fatal("unexpected command", command.Name)
	}
	if strings.Join(command.Args, " ") == "exec "+f.c.cfg.Paper+" test -S /run/aiql-broker/broker.sock" {
		if !recoveryExists(f.c.recovery.gate) {
			f.t.Fatal("safety mount probe preceded Gate")
		}
		return CommandResult{}, nil
	}
	if command.Args[0] == "inspect" {
		target := command.Args[len(command.Args)-1]
		if decisionArg(command.Args, "--type") == "container" {
			if decisionArg(command.Args, "--format") == "{{.Id}}" && target == f.c.cfg.Paper {
				if f.identityHook != nil {
					f.identityHook()
				}
				return CommandResult{Stdout: []byte(strings.Repeat("d", 64))}, nil
			}
			return CommandResult{ExitCode: 1, Stderr: []byte("Error: No such object: " + target)}, nil
		}
		if target == "aiql-live" {
			return CommandResult{Stdout: []byte("exited")}, nil
		}
		return CommandResult{Stdout: []byte("running|healthy|" + recoveryTestImage)}, nil
	}
	if decisionCommand(command.Args, "paper-control") != "" {
		f.t.Fatal("Trial used Portfolio worker/control authority")
	}
	if decisionArg(command.Args, "--task-context") != trialContextContainer {
		f.t.Fatal("Trial reused daily Runtime Context")
	}
	switch decisionCommand(command.Args, "paper-day") {
	case "plan":
		phase := decisionArg(command.Args, "--phase")
		sha := f.planSHA
		if f.planMismatch {
			sha = strings.Repeat("c", 64)
		}
		if phase == "trading-day" {
			market := "open"
			if f.marketClosed {
				market = "closed"
			}
			return recoveryTestObject(map[string]any{"status": "planned", "market": market, "trading_date": f.header.TrialDate, "plan_sha256": sha, "simulation": true, "live_effect": "none"}), nil
		}
		action := map[string]paperday.Action{"premarket": paperday.ActionPremarketDecision, "intraday": paperday.ActionIntradayDecision, "session": paperday.ActionSession}[phase]
		directive, err := f.plan.Resolve(action, f.now)
		if err != nil {
			return CommandResult{ExitCode: 1}, nil
		}
		return recoveryTestObject(map[string]any{"status": "due", "directive": directive, "plan_sha256": sha, "simulation": true, "live_effect": "none"}), nil
	case "accept-decision":
		f.accepts++
		decisionPath, inputPath := decisionArg(command.Args, "--decision"), decisionArg(command.Args, "--input-snapshot")
		if !strings.Contains(decisionPath, "/"+trialInboxName+"/") || !strings.Contains(inputPath, "/"+trialInboxName+"/") || !recoveryHas(command.Args, "--require-runtime-image") {
			f.t.Fatal("Trial receiving scope changed")
		}
		raw, err := os.ReadFile(f.inside(decisionPath))
		if err != nil {
			return CommandResult{ExitCode: 1}, nil
		}
		inputRaw, err := os.ReadFile(f.inside(inputPath))
		if err != nil {
			return CommandResult{ExitCode: 1}, nil
		}
		var input agentpaper.InputSnapshot
		_ = json.Unmarshal(inputRaw, &input)
		action := agentpaper.ActionCash
		if input.Phase == agentpaper.PhaseIntraday {
			action = agentpaper.ActionHold
		}
		return recoveryTestObject(map[string]any{"status": "accepted", "receipt": paperday.DecisionReceipt{TradingDate: f.header.TrialDate, Phase: input.Phase, Action: action, InputSHA256: recoveryHash(inputRaw), DecisionSHA256: recoveryHash(raw), OperationalReleaseID: f.header.OperationalReleaseID, Simulation: true, LiveEffect: "none"}, "plan_sha256": f.planSHA, "simulation": true, "live_effect": "none"}), nil
	case "session":
		f.sessionCalls++
		f.sessionTimeout = command.Timeout
		intent, _, pending, intentErr := runtimeCommandObservation(f.c.runtimeCommandPath())
		if intentErr != nil || !pending || intent.Action != "trial-session" || intent.InvocationID != f.c.cfg.Configuration["INVOCATION_ID"] || command.Args[1] != intent.ContainerID || intent.ContainerID != strings.Repeat("d", 64) {
			f.t.Fatal("Trial session lacks durable immutable container identity")
		}
		if f.locks.held[filepath.Join(f.c.cfg.StateDir, "control.lock")] == 0 || f.locks.held[filepath.Join(f.c.cfg.StateDir, "portfolio-runtime.lock")] == 0 || f.locks.held[filepath.Join(f.c.cfg.StateDir, "agent-paper-safety.lock")] > 0 {
			f.t.Fatal("Trial producer lock contract changed")
		}
		if f.sessionFailure {
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_TRIAL_TRACE")}, nil
		}
		if f.sessionTransport {
			return CommandResult{}, fail("control_command_timeout")
		}
		if f.sessionUnknown {
			return recoveryTestObject(map[string]any{"simulation": true, "live_effect": "none"}), nil
		}
		return recoveryTestObject(map[string]any{"session": agentpaper.SessionResult{TradingDate: f.header.TrialDate, IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true}, "simulation": true, "live_effect": "none"}), nil
	case "eod-safety":
		f.safetyCalls++
		if !recoveryExists(f.c.recovery.gate) || f.locks.held[filepath.Join(f.c.cfg.StateDir, "agent-paper-safety.lock")] > 0 {
			f.t.Fatal("Trial Safety Gate/lock ordering invalid")
		}
		result := recoveryTestObject(map[string]any{"execution_cleanup_ready": !f.safetyUnknown, "trading_date": f.now.Format(time.DateOnly), "was_open": false, "flattened": false, "reconciled": !f.safetyUnknown, "simulation": true, "live_effect": "none"})
		if f.safetyFailure {
			result.ExitCode = 1
		}
		return result, nil
	}
	f.t.Fatal("unregistered Trial Runtime command", command.Args)
	return CommandResult{}, nil
}

func (f *trialFixture) assertNoPrivate(out Outcome, err error) {
	f.t.Helper()
	raw, _ := json.Marshal(out)
	if strings.Contains(string(raw), "PRIVATE_TRIAL_TRACE") || err != nil && strings.Contains(err.Error(), "PRIVATE_TRIAL_TRACE") {
		f.t.Fatal("Trial private trace escaped")
	}
}
func (f *trialFixture) assertNormalPreserved() {
	f.t.Helper()
	raw, err := os.ReadFile(f.c.recovery.contextPath)
	if err != nil || string(raw) != "normal Context must survive" {
		f.t.Fatal("Trial changed normal Context")
	}
}

func TestTrialDecideSkipsFutureLateAndClosedWithoutPortfolioAuthority(t *testing.T) {
	for _, scenario := range []string{"future", "late", "closed", "gate", "plan_drift"} {
		t.Run(scenario, func(t *testing.T) {
			f := newTrialFixture(t)
			switch scenario {
			case "future":
				f.header.TrialDate = "2026-10-14"
				f.header.NotBefore = f.header.NotBefore.AddDate(0, 0, 1)
				f.header.ExpiresAt = f.header.ExpiresAt.AddDate(0, 0, 1)
				f.contexts()
			case "late":
				f.now = f.now.Add(3 * time.Hour)
			case "closed":
				f.marketClosed = true
			case "gate":
				f.write(f.c.recovery.gate, []byte("foreign gate"))
			case "plan_drift":
				f.planMismatch = true
			}
			out, err := f.c.TrialDecide(context.Background(), "premarket")
			f.assertNoPrivate(out, err)
			if len(f.models) != 0 || f.accepts != 0 {
				t.Fatal("ineligible Trial called model/receiver")
			}
			if scenario == "plan_drift" {
				if err == nil {
					t.Fatal("plan drift accepted")
				}
			} else if err != nil {
				t.Fatal(err)
			}
			f.assertNormalPreserved()
		})
	}
}

func TestTrialDecideRetriesFallbackPublishesOnceAndKeepsPrivateScope(t *testing.T) {
	f := newTrialFixture(t)
	f.modelFailures = 2
	out, err := f.c.TrialDecide(context.Background(), "premarket")
	f.assertNoPrivate(out, err)
	if err != nil || out.Status != "decision_ready" || out.Reason != "fallback" || strings.Join(f.models, ",") != "codex,codex,fallback" || len(f.sleeps) != 1 || f.sleeps[0] != 15*time.Second || f.accepts != 1 {
		t.Fatalf("%+v %v models=%v", out, err, f.models)
	}
	target := filepath.Join(f.c.cfg.Root, "paper/workspace/automation", trialInboxName, f.header.TrialDate, "premarket.json")
	before, err := os.ReadFile(target)
	if err != nil {
		t.Fatal(err)
	}
	out, err = f.c.TrialDecide(context.Background(), "premarket")
	if err != nil || out.Reason != "existing_decision" || len(f.models) != 3 {
		t.Fatal("duplicate Trial reran model", out, err)
	}
	after, _ := os.ReadFile(target)
	if string(before) != string(after) {
		t.Fatal("duplicate replaced immutable Trial decision")
	}
	workers := filepath.Join(filepath.Dir(target), "workers")
	entries, err := os.ReadDir(workers)
	if err != nil || len(entries) != 0 {
		t.Fatal("Trial private output remained")
	}
	f.assertNormalPreserved()
}

func TestTrialDecideRejectsBindingChangeAndModelDeadline(t *testing.T) {
	for _, scenario := range []string{"context", "deadline", "gate"} {
		t.Run(scenario, func(t *testing.T) {
			f := newTrialFixture(t)
			f.modelHook = func() {
				switch scenario {
				case "context":
					f.header.TaskID = "foreign-trial"
					f.contexts()
				case "deadline":
					f.now = f.now.Add(30 * time.Minute)
				case "gate":
					f.write(f.c.recovery.gate, []byte("new Gate"))
				}
			}
			out, err := f.c.TrialDecide(context.Background(), "premarket")
			f.assertNoPrivate(out, err)
			if err == nil || f.accepts != 0 {
				t.Fatal("changed Trial reached acceptance")
			}
			if _, err = os.Stat(filepath.Join(f.c.cfg.Root, "paper/workspace/automation", trialInboxName, "2026-10-13/premarket.json")); !os.IsNotExist(err) {
				t.Fatal("rejected decision was published")
			}
		})
	}
}

func TestTrialSessionUsesPlanLongBudgetAndProducerMutex(t *testing.T) {
	f := newTrialFixture(t)
	f.input("premarket")
	f.write(filepath.Join(f.c.cfg.Root, "paper/workspace/automation", trialInboxName, f.header.TrialDate, "premarket.json"), f.decision("premarket"))
	f.now = time.Date(2026, 10, 13, 8, 35, 0, 0, paperday.Taipei())
	out, err := f.c.TrialSession(context.Background())
	f.assertNoPrivate(out, err)
	timers, _ := f.plan.Timers()
	var expected time.Duration
	for _, timer := range timers {
		if timer.Action == paperday.ActionSession {
			expected = time.Duration(timer.TimeoutSeconds) * time.Second
		}
	}
	if err != nil || out.Status != "session_cash" || f.sessionCalls != 1 || f.sessionTimeout != expected || expected <= 25*time.Minute || expected > 8*time.Hour {
		t.Fatalf("%+v %v timeout=%s", out, err, f.sessionTimeout)
	}
	if _, _, pending, err := runtimeCommandObservation(f.c.runtimeCommandPath()); err != nil || pending {
		t.Fatal("verified Trial session left pending command", err)
	}
	for _, held := range f.locks.held {
		if held != 0 {
			t.Fatal("session lock leaked")
		}
	}
}

func TestTrialSessionRejectsIdentityProbeCrossingAdmission(t *testing.T) {
	f := newTrialFixture(t)
	f.input("premarket")
	f.write(filepath.Join(f.c.cfg.Root, "paper/workspace/automation", trialInboxName, f.header.TrialDate, "premarket.json"), f.decision("premarket"))
	f.now = time.Date(2026, 10, 13, 8, 45, 59, 0, paperday.Taipei())
	f.identityHook = func() { f.now = f.now.Add(2 * time.Second) }
	out, err := f.c.TrialSession(context.Background())
	f.assertNoPrivate(out, err)
	if err == nil || f.sessionCalls != 0 {
		t.Fatal("late identity capture entered session", out, err)
	}
	if _, _, pending, readErr := runtimeCommandObservation(f.c.runtimeCommandPath()); readErr != nil || pending {
		t.Fatal("never-dispatched session retained process marker", readErr)
	}
}

func TestTrialSessionUnknownTerminalRetainsIntentForSafety(t *testing.T) {
	for _, scenario := range []string{"nonzero", "transport", "invalid_terminal", "missing_invocation"} {
		t.Run(scenario, func(t *testing.T) {
			f := newTrialFixture(t)
			f.input("premarket")
			f.write(filepath.Join(f.c.cfg.Root, "paper/workspace/automation", trialInboxName, f.header.TrialDate, "premarket.json"), f.decision("premarket"))
			f.now = time.Date(2026, 10, 13, 8, 35, 0, 0, paperday.Taipei())
			switch scenario {
			case "nonzero":
				f.sessionFailure = true
			case "transport":
				f.sessionTransport = true
			case "invalid_terminal":
				f.sessionUnknown = true
			case "missing_invocation":
				delete(f.c.cfg.Configuration, "INVOCATION_ID")
			}
			out, err := f.c.TrialSession(context.Background())
			f.assertNoPrivate(out, err)
			if err == nil || f.timers || !recoveryExists(f.c.recovery.gate) {
				t.Fatalf("unverified Trial session was not paused: %+v %v", out, err)
			}
			_, _, pending, readErr := runtimeCommandObservation(f.c.runtimeCommandPath())
			if readErr != nil || pending != (scenario != "missing_invocation") {
				t.Fatal("Runtime marker does not reflect possible producer", pending, readErr)
			}
			if scenario == "missing_invocation" {
				if f.sessionCalls != 0 {
					t.Fatal("session without systemd identity ran")
				}
				return
			}
			if f.sessionCalls != 1 {
				t.Fatal("unexpected session attempts", f.sessionCalls)
			}
			f.now = time.Date(2026, 10, 13, 13, 44, 0, 0, paperday.Taipei())
			out, err = f.c.TrialSafety(context.Background(), true)
			f.assertNoPrivate(out, err)
			if err == nil || f.safetyCalls != 1 || !recoveryExists(f.c.recovery.gate) || !recoveryExists(f.c.runtimeCommandPath()) {
				t.Fatal("flat Safety erased unknown Runtime lifetime", out, err)
			}
			for _, path := range f.c.trialContextPaths() {
				if !recoveryExists(path) {
					t.Fatal("pending producer lost Trial Context")
				}
			}
		})
	}
}

func TestTrialSafetyRetiresOnlyVerifiedOwnContextAfterStoppingConsumers(t *testing.T) {
	for _, state := range []string{"active", "activating"} {
		t.Run(state, func(t *testing.T) {
			f := newTrialFixture(t)
			f.now = time.Date(2026, 10, 13, 13, 44, 0, 0, paperday.Taipei())
			self := "aiql-qualified-paper-trial-eod.service"
			f.services[self] = state
			if state == "activating" {
				f.jobs[self] = "197"
			}
			f.invocations[self] = f.c.cfg.Configuration["INVOCATION_ID"]
			out, err := f.c.TrialSafety(context.Background(), false)
			f.assertNoPrivate(out, err)
			if err != nil || out.Status != "paused_after_single_trial_day" || f.safetyCalls != 1 || f.timers || recoveryExists(f.c.recovery.gate) {
				t.Fatalf("%+v %v", out, err)
			}
			for _, path := range f.c.trialContextPaths() {
				if recoveryExists(path) {
					t.Fatal("completed Trial Context remained")
				}
			}
			f.assertNormalPreserved()
		})
	}
}

func TestTrialSafetyUnknownForeignOrInflightKeepsContextAndGate(t *testing.T) {
	for _, scenario := range []string{"unknown", "active_session", "normal_session", "normal_service_unknown", "foreign_invocation", "foreign_start_job", "self_stopping", "changed_context", "producer_inflight", "foreign_gate", "pending_runtime", "pending_future", "invalid_runtime_marker"} {
		t.Run(scenario, func(t *testing.T) {
			f := newTrialFixture(t)
			f.now = time.Date(2026, 10, 13, 13, 44, 0, 0, paperday.Taipei())
			switch scenario {
			case "unknown":
				f.safetyUnknown = true
			case "active_session":
				f.services["aiql-qualified-paper-trial-session.service"] = "active"
			case "normal_session":
				f.services["aiql-agent-paper-session.service"] = "active"
			case "normal_service_unknown":
				f.services["aiql-agent-paper-session.service"] = "unknown"
			case "foreign_invocation":
				f.services["aiql-qualified-paper-trial-eod.service"] = "active"
				f.invocations["aiql-qualified-paper-trial-eod.service"] = strings.Repeat("b", 32)
			case "foreign_start_job":
				f.services["aiql-qualified-paper-trial-eod.service"] = "activating"
				f.jobs["aiql-qualified-paper-trial-eod.service"] = "197"
				f.invocations["aiql-qualified-paper-trial-eod.service"] = strings.Repeat("b", 32)
			case "self_stopping":
				f.services["aiql-qualified-paper-trial-eod.service"] = "deactivating"
				f.jobs["aiql-qualified-paper-trial-eod.service"] = "197"
				f.invocations["aiql-qualified-paper-trial-eod.service"] = f.c.cfg.Configuration["INVOCATION_ID"]
			case "changed_context":
				f.pauseHook = func() { f.header.TaskID = "foreign-task"; f.contexts() }
			case "producer_inflight":
				f.locks.external[filepath.Join(f.c.cfg.StateDir, "portfolio-runtime.lock")] = 1
			case "foreign_gate":
				f.write(f.c.recovery.gate, []byte("foreign gate"))
			case "pending_runtime", "pending_future":
				f.write(f.c.runtimeCommandPath(), recoveryCanonical(runtimeCommandIntent{SchemaVersion: 1, InvocationID: strings.Repeat("b", 32), ContainerID: strings.Repeat("d", 64), Action: "trial-session", IssuedAt: f.now.Add(-time.Hour)}))
				if scenario == "pending_future" {
					f.header.TrialDate = "2026-10-14"
					f.header.NotBefore = f.header.NotBefore.AddDate(0, 0, 1)
					f.header.ExpiresAt = f.header.ExpiresAt.AddDate(0, 0, 1)
					f.contexts()
				}
			case "invalid_runtime_marker":
				f.write(f.c.runtimeCommandPath(), []byte("PRIVATE_TRIAL_TRACE"))
			}
			out, err := f.c.TrialSafety(context.Background(), false)
			f.assertNoPrivate(out, err)
			if err == nil || f.safetyCalls != 1 || f.timers || !recoveryExists(f.c.recovery.gate) {
				t.Fatalf("%+v %v", out, err)
			}
			for _, path := range f.c.trialContextPaths() {
				if !recoveryExists(path) {
					t.Fatal("unsafe/foreign Context removed")
				}
			}
			f.assertNormalPreserved()
			if scenario == "pending_runtime" || scenario == "pending_future" {
				raw, readErr := os.ReadFile(f.c.recovery.gate)
				if readErr != nil || !strings.Contains(string(raw), "service_killed") || !strings.Contains(string(raw), strings.Repeat("d", 64)) || !recoveryExists(f.c.runtimeCommandPath()) {
					t.Fatal("orphaned Runtime evidence lost", readErr)
				}
			}
		})
	}
}

func TestTrialFailureSafetyDoesNotWaitForContextOrProducer(t *testing.T) {
	f := newTrialFixture(t)
	for _, path := range f.c.trialContextPaths() {
		_ = os.Remove(path)
	}
	f.safetyFailure = true
	f.locks.external[filepath.Join(f.c.cfg.StateDir, "portfolio-runtime.lock")] = 1
	out, err := f.c.TrialSafety(context.Background(), true)
	f.assertNoPrivate(out, err)
	if err == nil || f.safetyCalls != 1 || f.timers || !recoveryExists(f.c.recovery.gate) {
		t.Fatal("missing Context suppressed safety")
	}
}

func TestTrialDeactivatePausesWithoutInventingFlatness(t *testing.T) {
	for _, future := range []bool{false, true} {
		t.Run(fmt.Sprint(future), func(t *testing.T) {
			f := newTrialFixture(t)
			if future {
				f.header.TrialDate = "2026-10-14"
				f.header.NotBefore = f.header.NotBefore.AddDate(0, 0, 1)
				f.header.ExpiresAt = f.header.ExpiresAt.AddDate(0, 0, 1)
				f.contexts()
			}
			out, err := f.c.TrialDeactivate(context.Background())
			if err != nil || f.timers || f.safetyCalls != 0 {
				t.Fatalf("%+v %v", out, err)
			}
			for _, path := range f.c.trialContextPaths() {
				if recoveryExists(path) == future {
					t.Fatal("Context retirement did not preserve safety unknown")
				}
			}
			if !future && out.Status != "paused_context_retained" {
				t.Fatal("unknown safety claimed retirement")
			}
			f.assertNormalPreserved()
		})
	}
}

func TestTrialDeactivateGatesInflightEntryAndNeverClearsForeignOrPendingProof(t *testing.T) {
	for _, scenario := range []string{"inflight", "future", "future_inflight", "future_foreign_gate", "future_pending"} {
		t.Run(scenario, func(t *testing.T) {
			f := newTrialFixture(t)
			if strings.HasPrefix(scenario, "future") {
				f.header.TrialDate = "2026-10-14"
				f.header.NotBefore = f.header.NotBefore.AddDate(0, 0, 1)
				f.header.ExpiresAt = f.header.ExpiresAt.AddDate(0, 0, 1)
				f.contexts()
			}
			if strings.Contains(scenario, "inflight") {
				f.locks.external[filepath.Join(f.c.cfg.StateDir, "portfolio-runtime.lock")] = 1
			}
			if scenario == "future_foreign_gate" {
				f.write(f.c.recovery.gate, []byte("foreign safety"))
			}
			if scenario == "future_pending" {
				f.write(f.c.runtimeCommandPath(), recoveryCanonical(runtimeCommandIntent{SchemaVersion: 1, InvocationID: strings.Repeat("b", 32), ContainerID: strings.Repeat("d", 64), Action: "trial-session", IssuedAt: f.now}))
			}
			f.pauseHook = func() {
				if !recoveryExists(f.c.recovery.gate) {
					t.Fatal("timers paused before new-entry Gate existed")
				}
			}
			out, err := f.c.TrialDeactivate(context.Background())
			if f.timers || f.safetyCalls != 0 || f.sessionCalls != 0 {
				t.Fatal("deactivate changed reduction authority")
			}
			if scenario == "future" {
				if err != nil || out.Status != "paused" || recoveryExists(f.c.recovery.gate) {
					t.Fatal("unused future Context not retired", out, err)
				}
				return
			}
			if !recoveryExists(f.c.recovery.gate) || !recoveryExists(f.c.trialContextPaths()[0]) || out.Status != "paused_context_retained" {
				t.Fatal("unproven producer lost Gate/Context", out, err)
			}
			if scenario == "inflight" && err != nil {
				t.Fatal(err)
			}
			if scenario != "inflight" && err == nil {
				t.Fatal("unproven future retirement claimed success")
			}
		})
	}
}

func TestTrialSafetyCleansOnlyArchivedCycleOwnedByTrial(t *testing.T) {
	for _, foreign := range []bool{false, true} {
		t.Run(fmt.Sprint(foreign), func(t *testing.T) {
			f := newTrialFixture(t)
			f.now = time.Date(2026, 10, 13, 13, 44, 0, 0, paperday.Taipei())
			workspace := filepath.Join(f.c.cfg.Root, "paper/workspace")
			owner := f.header.TaskID
			if foreign {
				owner = "foreign-task"
			}
			broker := filepath.Join(workspace, "automation/agent-paper-broker-context.json")
			f.write(broker, recoveryCanonical(map[string]any{"task_id": owner, "mode": "simulation"}))
			market := filepath.Join(workspace, "automation/agent-paper-market-context.json")
			f.write(market, recoveryCanonical(map[string]any{"status": "active", "realtime_market_data": map[string]any{"source": "sinopac_shioaji", "environment": "production_market_data", "read_only_login_approved": true, "account_queries": false, "trading": false, "subscribe_trade": false}}))
			id := "agent-paper-20261013-entry"
			auth := recoveryCanonical(map[string]any{"task_id": owner, "mode": "simulation", "source_tool": "risk", "authorized": true, "overridable": false})
			authPath := filepath.Join(workspace, "execution/authorizations", id+".json")
			f.write(authPath, auth)
			request := filepath.Join(workspace, "broker/executions", id, "request.json")
			f.write(request, recoveryCanonical(map[string]any{"task_id": owner, "mode": "simulation", "client_order_id": id, "authorization_sha256": recoveryHash(auth)}))
			other := filepath.Join(workspace, "broker/executions/agent-paper-20261012-entry/request.json")
			f.write(other, []byte("other day"))
			out, err := f.c.TrialSafety(context.Background(), false)
			f.assertNoPrivate(out, err)
			if foreign {
				if err == nil || !recoveryExists(broker) || !recoveryExists(authPath) || !recoveryExists(f.c.trialContextPaths()[0]) {
					t.Fatal("foreign execution was deleted")
				}
			} else {
				if err != nil || recoveryExists(broker) || recoveryExists(authPath) || recoveryExists(request) || recoveryExists(market) {
					t.Fatalf("owned archived transports remained: %+v %v", out, err)
				}
			}
			if raw, err := os.ReadFile(other); err != nil || string(raw) != "other day" {
				t.Fatal("another date was touched")
			}
		})
	}
}

// The Runtime's record of a definitive evidence failure refuses the Trial
// session before the producer runs; the Trial's safety paths never read it.
func TestTrialSessionRefusesTheEntryWhileTheEvidenceIsRecordedInvalid(t *testing.T) {
	f := newTrialFixture(t)
	f.input("premarket")
	f.write(filepath.Join(f.c.cfg.Root, "paper/workspace/automation", trialInboxName, f.header.TrialDate, "premarket.json"), f.decision("premarket"))
	f.write(f.c.recovery.evidenceInvalidPath(), []byte(`{"schema_version":1,"invalid":true}`))
	f.now = time.Date(2026, 10, 13, 8, 35, 0, 0, paperday.Taipei())
	out, err := f.c.TrialSession(context.Background())
	f.assertNoPrivate(out, err)
	recoveryWantCode(t, err, "runtime_evidence_invalid")
	if f.sessionCalls != 0 {
		t.Fatal("the Trial session must not start on recorded-invalid evidence", out)
	}
	if _, _, pending, readErr := runtimeCommandObservation(f.c.runtimeCommandPath()); readErr != nil || pending {
		t.Fatal("a refused session must not leave a pending command", readErr)
	}
}
