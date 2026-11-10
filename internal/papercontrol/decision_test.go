package papercontrol

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

type decisionFixture struct {
	judgments                                                                                        []map[string]string
	t                                                                                                *testing.T
	c                                                                                                *Controller
	now                                                                                              time.Time
	plan                                                                                             paperday.Plan
	calendar                                                                                         tradingcalendar.Calendar
	binding                                                                                          Binding
	locks                                                                                            *recoveryTestLocks
	started, finished                                                                                *opsruntime.PaperWorkerReceipt
	canonical                                                                                        map[string]bool
	calls                                                                                            []Command
	models                                                                                           []string
	modelReasons                                                                                     []string
	outputs                                                                                          []string
	sleeps                                                                                           []time.Duration
	events                                                                                           []Event
	runtimeFailures                                                                                  int
	fallbackFailure, captureFailure, finishFailure, claimRace, acceptCommitsButFails, cleanupFailure bool
	acceptFailures, accepts, finishes                                                                int
	cashReason                                                                                       string
	manualCash                                                                                       bool
	modelHook                                                                                        func(context.Context)
}

func newDecisionFixture(t *testing.T) *decisionFixture {
	t.Helper()
	adapterRoute(t)
	root := t.TempDir()
	source, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	plan, _, err := paperday.LoadDaily(source)
	if err != nil {
		t.Fatal(err)
	}
	calendar, err := tradingcalendar.Load(filepath.Join(source, "rules/calendars/taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	f := &decisionFixture{t: t, now: time.Date(2026, 10, 13, 8, 20, 0, 0, paperday.Taipei()), plan: plan, calendar: calendar, locks: &recoveryTestLocks{held: map[string]int{}}, canonical: map[string]bool{}}
	contextRaw := recoveryCanonical(recoveryObject{"daily_context_schema_version": 1, "operational_release_id": "fixture-release", "exact_image_digest": recoveryTestImage})
	f.binding = Binding{ReleaseID: "fixture-release", ContextSHA256: recoveryHash(contextRaw), ProgramSHA256: strings.Repeat("b", 64), ImageDigest: recoveryTestImage}
	f.c, err = NewController(Config{Root: root, StateDir: filepath.Join(root, "host"), Runner: recoveryTestRunner(f.run), Locks: f.locks, Now: func() time.Time { return f.now }, Sleep: func(ctx context.Context, d time.Duration) error {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		f.sleeps = append(f.sleeps, d)
		f.now = f.now.Add(d)
		return nil
	}, ShareFile: func(string) error { return nil }, Emit: func(e Event) { f.events = append(f.events, e) }, Configuration: map[string]string{"INVOCATION_ID": strings.Repeat("a", 32)}})
	if err != nil {
		t.Fatal(err)
	}
	f.write(f.c.recovery.contextPath, contextRaw)
	return f
}

func (f *decisionFixture) write(path string, raw []byte) {
	f.t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		f.t.Fatal(err)
	}
	if err := os.WriteFile(path, raw, 0600); err != nil {
		f.t.Fatal(err)
	}
}
func decisionArg(args []string, name string) string {
	for i, v := range args {
		if v == name && i+1 < len(args) {
			return args[i+1]
		}
	}
	return ""
}
func decisionCommand(args []string, group string) string {
	for i, v := range args {
		if v == group && i+1 < len(args) {
			return args[i+1]
		}
	}
	return ""
}
func (f *decisionFixture) hasAction(action string) bool {
	for _, call := range f.calls {
		if decisionCommand(call.Args, "paper-control") == action || decisionCommand(call.Args, "paper-day") == action {
			return true
		}
	}
	return false
}
func (f *decisionFixture) run(ctx context.Context, command Command) (CommandResult, error) {
	f.calls = append(f.calls, command)
	if command.Name == "systemctl" {
		f.t.Fatal("unexpected OS operation", command.Args)
	}
	if command.Name == adapterTool {
		for _, held := range f.locks.held {
			if held != 0 {
				f.t.Fatal("decision work held a Portfolio or safety lock")
			}
		}
		if _, ok := ctx.Deadline(); !ok {
			f.t.Fatal("capability escaped decision deadline")
		}
		switch command.Args[0] {
		case "prepare-input":
			if f.captureFailure {
				return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET_TRACE")}, nil
			}
			phase, inbox := command.Args[1], command.Args[3]
			if command.Args[2] != decisionContextPath {
				f.t.Fatal("input producer Context changed")
			}
			selection := agentpaper.DailySelectionSource{Mode: "ai"}
			if f.manualCash {
				selection.Mode, selection.StrategyID = "manual", "cash"
			}
			input := agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: f.now.Format(time.DateOnly), Phase: agentpaper.Phase(phase), IssuedAt: f.now, ExpiresAt: f.now.Add(25 * time.Minute), OperationalReleaseID: f.binding.ReleaseID, TaskContextSHA256: f.binding.ContextSHA256, ExactImageDigest: f.binding.ImageDigest, Position: agentpaper.PaperPosition{Verified: true}, CashOnlyReason: f.cashReason, Selection: selection, Simulation: true, LiveEffect: "none"}
			f.write(filepath.Join(inbox, f.now.Format(time.DateOnly), phase+".input.json"), recoveryCanonical(input))
			return CommandResult{}, nil
		case "run-model":
			if strings.Contains(strings.Join(command.Args, " "), "runtime.sqlite3") {
				f.t.Fatal("model received SQLite capability")
			}
			if command.Timeout != 8*time.Minute {
				f.t.Fatal("model time budget changed")
			}
			mode, output := command.Args[2], command.Args[4]
			reason := ""
			if len(command.Args) > 7 {
				reason = command.Args[7]
			}
			f.models = append(f.models, mode)
			f.modelReasons = append(f.modelReasons, reason)
			f.outputs = append(f.outputs, output)
			if f.modelHook != nil {
				f.modelHook(ctx)
			}
			if mode == "runtime" && f.runtimeFailures > 0 {
				f.runtimeFailures--
				return CommandResult{ExitCode: 1, Stdout: []byte("PRIVATE_SECRET_TRACE"), Stderr: []byte("PRIVATE_SECRET_TRACE")}, nil
			}
			if mode == "fallback" && f.fallbackFailure {
				return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET_TRACE")}, nil
			}
			f.write(filepath.Join(output, "paper-decision.json"), []byte(`{"proposal":"PRIVATE_SECRET_TRACE"}`))
			return CommandResult{}, nil
		}
		f.t.Fatal("unregistered capability", command.Args)
	}
	if command.Name != "docker" {
		f.t.Fatal("unexpected capability", command.Name)
	}
	if len(command.Args) > 0 && command.Args[0] == "inspect" {
		if f.cleanupFailure {
			return CommandResult{ExitCode: 1, Stderr: []byte("daemon unavailable PRIVATE_SECRET_TRACE")}, nil
		}
		target := command.Args[len(command.Args)-1]
		return CommandResult{ExitCode: 1, Stderr: []byte("Error: No such object: " + target)}, nil
	}
	switch decisionCommand(command.Args, "paper-control") {
	case "plan":
		work, err := f.plan.PortfolioWork(f.calendar, f.now)
		if err != nil {
			f.t.Fatal(err)
		}
		timers, err := f.plan.PortfolioTimers()
		if err != nil {
			f.t.Fatal(err)
		}
		return recoveryTestObject(planResponse{Status: "observed", Binding: f.binding, Plan: f.plan, Work: work, Timers: timers, ObservedAt: f.now, LiveEffect: "none"}), nil
	case "worker":
		value := opsruntime.PaperWorkerReceipt{}
		if f.started != nil {
			value = *f.started
		}
		return recoveryTestObject(map[string]any{"status": "observed", "found": f.started != nil, "receipt": value}), nil
	case "start-worker":
		var receipt opsruntime.PaperWorkerReceipt
		if json.Unmarshal(command.Input, &receipt) != nil {
			f.t.Fatal("invalid receipt")
		}
		receipt.SchemaVersion, receipt.Status = 1, "running"
		claimed := f.started == nil && !f.claimRace
		if claimed {
			f.started = &receipt
		}
		return recoveryTestObject(map[string]any{"status": "observed", "claimed": claimed, "receipt": receipt}), nil
	case "finish-worker":
		f.finishes++
		if f.finishFailure {
			return CommandResult{ExitCode: 1}, nil
		}
		var receipt opsruntime.PaperWorkerReceipt
		if json.Unmarshal(command.Input, &receipt) != nil || f.started == nil || receipt.InvocationID != f.started.InvocationID || receipt.ProgramSHA256 != f.started.ProgramSHA256 {
			f.t.Fatal("foreign terminal receipt")
		}
		if _, ok := ctx.Deadline(); !ok || ctx.Err() != nil {
			f.t.Fatal("finish did not receive its own bounded lifetime")
		}
		f.finished = &receipt
		return recoveryTestObject(map[string]any{"status": "recorded", "live_effect": "none"}), nil
	}
	switch decisionCommand(command.Args, "paper-day") {
	case "restore-decision":
		return recoveryTestObject(map[string]any{"status": "observed", "restored": f.canonical[decisionArg(command.Args, "--phase")], "live_effect": "none"}), nil
	case "accept-selection":
		f.accepts++
		proposal := decisionArg(command.Args, "--proposal")
		if !strings.Contains(proposal, "/workers/") || !strings.HasPrefix(proposal, "/opt/aiql/workspace/automation/agent-paper-inbox/") {
			f.t.Fatal("proposal was published over a canonical/shared transport", proposal)
		}
		phase := f.started.Phase
		inbox := "/opt/aiql/workspace/automation/agent-paper-inbox/" + f.started.TradingDate + "/"
		for flag, want := range map[string]string{"--input-snapshot": inbox + phase + ".input.json", "--task-context": decisionContextPath, "--db": "/var/lib/aiql/runtime.sqlite3", "--environment": "paper", "--repository-root": "/opt/aiql"} {
			if decisionArg(command.Args, flag) != want {
				f.t.Fatalf("acceptance changed %s: %q", flag, decisionArg(command.Args, flag))
			}
		}
		if decisionArg(command.Args, "--premarket-decision") != "" {
			f.t.Fatal("the signal acceptance carried a retired premarket binding")
		}
		if f.acceptCommitsButFails {
			f.canonical[phase] = true
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET_TRACE")}, nil
		}
		if f.acceptFailures > 0 {
			f.acceptFailures--
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET_TRACE")}, nil
		}
		f.canonical[phase] = true
		return recoveryTestObject(map[string]any{"status": "accepted", "receipt": paperday.DecisionReceipt{TradingDate: f.started.TradingDate, Phase: agentpaper.Phase(phase), OperationalReleaseID: f.started.ReleaseID, Simulation: true, LiveEffect: "none"}, "live_effect": "none"}), nil
	}
	if answer, ok := multiDayRuleReadyFixture(decisionCommand(command.Args, "paper-portfolio"), decisionArg(command.Args, "--trading-date")); ok {
		return recoveryTestObject(answer), nil
	}
	if decisionCommand(command.Args, "paper-day") == "record-judgment" {
		f.judgments = append(f.judgments, judgmentArgs(command.Args))
		return recoveryTestObject(recoveryObject{"status": "recorded", "live_effect": "none"}), nil
	}
	f.t.Fatal("unexpected command", command.Args)
	return CommandResult{}, nil
}

func (f *decisionFixture) decide(phase string) (Outcome, error) {
	f.t.Helper()
	out, err := f.c.Decide(context.Background(), phase)
	raw, _ := json.Marshal(out)
	if strings.Contains(string(raw), "PRIVATE_SECRET_TRACE") || err != nil && strings.Contains(err.Error(), "PRIVATE_SECRET_TRACE") {
		f.t.Fatal("private model diagnostics escaped")
	}
	for _, path := range f.outputs {
		if _, statErr := os.Stat(path); !os.IsNotExist(statErr) {
			f.t.Fatal("private model output survived", path)
		}
	}
	return out, err
}

func TestDecisionLateCatchupAndGateNeverStartModel(t *testing.T) {
	for _, scenario := range []string{"late", "gate", "duplicate", "claim_race"} {
		t.Run(scenario, func(t *testing.T) {
			f := newDecisionFixture(t)
			phase := "premarket"
			switch scenario {
			case "late":
				f.now = time.Date(2026, 10, 13, 8, 36, 0, 0, paperday.Taipei())
			case "gate":
				f.write(f.c.recovery.gate, []byte("owned elsewhere"))
			case "duplicate":
				f.started = &opsruntime.PaperWorkerReceipt{ReleaseID: f.binding.ReleaseID, ContextSHA256: f.binding.ContextSHA256, ProgramSHA256: f.binding.ProgramSHA256, ImageDigest: f.binding.ImageDigest, TradingDate: f.now.Format(time.DateOnly), Phase: phase}
			case "claim_race":
				f.claimRace = true
			}
			out, err := f.decide(phase)
			if err != nil || len(f.models) != 0 || f.accepts != 0 || f.hasAction("restore-decision") || f.hasAction("record-deferred-wake") {
				t.Fatalf("%+v %v", out, err)
			}
			if scenario == "late" && (out.Status != "skipped" || out.Reason != "deadline" || f.hasAction("worker")) {
				t.Fatal("late invocation touched premarket/worker state")
			}
		})
	}
}

func TestDecisionRetriesAndFallbackStayInPrivateInvocation(t *testing.T) {
	for name, tc := range map[string]struct {
		failures     int
		cash, manual bool
		wantModels   int
		wantReason   string
	}{"runtime": {wantModels: 1, wantReason: "runtime"}, "retry": {failures: 1, wantModels: 2, wantReason: "runtime"}, "fallback": {failures: 2, wantModels: 3, wantReason: "chooser_unavailable"}, "data_cash": {cash: true, wantModels: 1, wantReason: "input_unavailable"}, "owner_cash": {manual: true, wantModels: 1, wantReason: "owner_cash"}} {
		t.Run(name, func(t *testing.T) {
			f := newDecisionFixture(t)
			f.runtimeFailures = tc.failures
			if tc.cash {
				f.cashReason = "market_data_unavailable"
			}
			f.manualCash = tc.manual
			other := filepath.Join(f.c.cfg.Root, "paper/workspace/automation/agent-paper-inbox/2026-10-13/workers/other/keep.json")
			f.write(other, []byte("other worker"))
			out, err := f.decide("premarket")
			if err != nil || out.Status != "decision_accepted" || out.Reason != tc.wantReason || len(f.models) != tc.wantModels || f.accepts != 1 || f.finished == nil || f.finished.Status != "succeeded" || f.finished.Reason != "decision_accepted" || f.finishes != 1 {
				t.Fatalf("%+v %v models=%v finish=%+v", out, err, f.models, f.finished)
			}
			if tc.failures > 0 && (len(f.sleeps) != 1 || f.sleeps[0] != 15*time.Second) {
				t.Fatal("retry delay changed")
			}
			seen := map[string]bool{}
			for _, output := range f.outputs {
				if seen[output] {
					t.Fatal("attempt overwrote private proposal")
				}
				seen[output] = true
			}
			if raw, err := os.ReadFile(other); err != nil || string(raw) != "other worker" {
				t.Fatal("foreign worker output removed")
			}
		})
	}
}

func TestDecisionAcceptanceRejectionAndLostResponse(t *testing.T) {
	for _, scenario := range []string{"rejected", "both_rejected", "lost_response"} {
		t.Run(scenario, func(t *testing.T) {
			f := newDecisionFixture(t)
			f.acceptFailures = 1
			if scenario == "both_rejected" {
				f.acceptFailures = 2
			}
			if scenario == "lost_response" {
				f.acceptCommitsButFails = true
			}
			out, err := f.decide("premarket")
			// The worker's terminal is a host control event the Agent can read.
			controlStatus := func() string {
				page, err := readControlEvents(f.c.cfg, f.now.Format(time.DateOnly), 0)
				if err != nil {
					t.Fatal(err)
				}
				for _, raw := range page["events"].([]json.RawMessage) {
					var event recoveryObject
					if json.Unmarshal(raw, &event) == nil && event["stage"] == "decision.premarket" {
						return recoveryString(event, "status") + ":" + recoveryString(event, "error_code")
					}
				}
				return ""
			}
			if scenario == "both_rejected" {
				if err == nil || f.finished == nil || f.finished.Status != "failed" || f.finished.Reason != "selection_rejected" {
					t.Fatalf("%+v %v %+v", out, err, f.finished)
				}
				if controlStatus() != "failed:selection_rejected" {
					t.Fatalf("control event: %q", controlStatus())
				}
				return
			}
			if err != nil || f.finished == nil || f.finished.Status != "succeeded" {
				t.Fatalf("%+v %v %+v", out, err, f.finished)
			}
			if scenario == "rejected" && (len(f.models) != 2 || f.models[1] != "fallback" || f.modelReasons[1] != "selection_rejected" || f.accepts != 2) {
				t.Fatal("rejection did not use one isolated fallback")
			}
			if scenario == "rejected" && controlStatus() != "fallback:selection_rejected" {
				t.Fatalf("fallback control event: %q", controlStatus())
			}
			if scenario == "lost_response" && controlStatus() != "" {
				t.Fatalf("a succeeded day wrote a control event: %q", controlStatus())
			}
			if scenario == "lost_response" && (len(f.models) != 1 || f.accepts != 1 || out.Reason != "canonical_replay") {
				t.Fatal("durable acceptance caused another model attempt")
			}
		})
	}
}

func TestDecisionBindingGateAndSlowModelCannotReachAcceptance(t *testing.T) {
	for _, scenario := range []string{"binding", "gate", "slow", "context_removed"} {
		t.Run(scenario, func(t *testing.T) {
			f := newDecisionFixture(t)
			f.modelHook = func(ctx context.Context) {
				unlock, err := f.locks.Lock(ctx, filepath.Join(f.c.cfg.StateDir, "agent-paper-safety.lock"), time.Second)
				if err != nil {
					t.Fatal(err)
				}
				_ = unlock()
				switch scenario {
				case "binding":
					f.binding.ProgramSHA256 = strings.Repeat("c", 64)
				case "gate":
					f.write(f.c.recovery.gate, []byte("control gate"))
				case "slow":
					f.now = f.now.Add(30 * time.Minute)
				case "context_removed":
					if err := os.Remove(f.c.recovery.contextPath); err != nil {
						t.Fatal(err)
					}
				}
			}
			out, err := f.decide("premarket")
			if err == nil || f.accepts != 0 || len(f.models) != 1 || f.finished == nil || f.finished.Status != "failed" || f.hasAction("record-deferred-wake") {
				t.Fatalf("%+v %v finish=%+v", out, err, f.finished)
			}
			if scenario == "slow" && f.finished.Reason != "worker_timeout" {
				t.Fatal("deadline loss was hidden", f.finished.Reason)
			}
		})
	}
}

func TestDecisionCaptureFallbackAndReceiptFailuresRemainVisible(t *testing.T) {
	for _, scenario := range []string{"capture", "fallback", "finish", "cleanup"} {
		t.Run(scenario, func(t *testing.T) {
			f := newDecisionFixture(t)
			switch scenario {
			case "capture":
				f.captureFailure = true
			case "fallback":
				f.runtimeFailures = 2
				f.fallbackFailure = true
			case "finish":
				f.finishFailure = true
			case "cleanup":
				f.cleanupFailure = true
			}
			out, err := f.decide("premarket")
			if err == nil || out.Status != "failed" || f.finishes != 1 {
				t.Fatalf("%+v %v", out, err)
			}
			if scenario == "capture" && (len(f.models) != 0 || f.finished.Reason != "capture_failed") {
				t.Fatal("invalid capture fabricated a fallback input")
			}
			if scenario == "fallback" && (f.accepts != 0 || f.finished.Status != "failed") {
				t.Fatal("fallback failure hidden")
			}
			if scenario == "cleanup" && (len(f.models) != 1 || f.accepts != 0 || len(f.sleeps) != 0 || f.finished.Status != "failed") {
				t.Fatal("uncertain cleanup allowed another model attempt")
			}
		})
	}
}

func TestDecisionRefusesTheRetiredIntradayPhase(t *testing.T) {
	f := newDecisionFixture(t)
	f.now = time.Date(2026, 10, 13, 11, 0, 0, 0, paperday.Taipei())
	if out, err := f.decide("intraday"); err == nil || len(f.models) != 0 || f.accepts != 0 || len(f.calls) != 0 {
		t.Fatalf("%+v %v", out, err)
	}
}
