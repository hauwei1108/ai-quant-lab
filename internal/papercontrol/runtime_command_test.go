package papercontrol

import (
	"context"
	"os"
	"strings"
	"testing"
	"time"
)

func TestRuntimeCommandRetainsEveryUnknownTerminalAndTargetsCapturedID(t *testing.T) {
	for _, kind := range []string{"success", "nonzero", "transport", "malformed", "unknown_status", "contradictory_pending", "unproven_rejection"} {
		t.Run(kind, func(t *testing.T) {
			f := newDecisionFixture(t)
			id := strings.Repeat("c", 64)
			calls := 0
			f.c.cfg.Runner = recoveryTestRunner(func(_ context.Context, cmd Command) (CommandResult, error) {
				if cmd.Name == "docker" && cmd.Args[0] == "inspect" {
					return CommandResult{Stdout: []byte(id)}, nil
				}
				calls++
				if cmd.Args[1] != id {
					t.Fatal("exec used a movable container name", cmd.Args)
				}
				if kind == "transport" {
					return CommandResult{}, fail("control_command_timeout")
				}
				if kind == "malformed" {
					return CommandResult{Stdout: []byte("PRIVATE_UNKNOWN")}, nil
				}
				terminal := map[string]any{"status": "filled", "day_lane_flat": false, "multi_day_held": false, "pending_order": false, "broker_order_created": true, "transaction_authority": true, "simulation": true, "live_effect": "none"}
				if kind == "unknown_status" {
					terminal["status"] = "UNKNOWN"
				}
				if kind == "contradictory_pending" {
					terminal["pending_order"] = true
				}
				if kind == "unproven_rejection" {
					terminal["status"] = "rejected"
					terminal["transaction_authority"] = false
					terminal["broker_order_created"] = false
				}
				r := recoveryTestObject(terminal)
				if kind == "nonzero" {
					r.ExitCode = 1
				}
				return r, nil
			})
			cmd := Command{Name: "docker", Args: []string{"exec", f.c.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-portfolio", "open"}, Timeout: time.Minute}
			_, err := f.c.runTrackedRuntime(context.Background(), "open", cmd)
			if calls != 1 || (err != nil) != (kind != "success") {
				t.Fatalf("calls=%d err=%v", calls, err)
			}
			intent, _, found, e := runtimeCommandObservation(f.c.runtimeCommandPath())
			if e != nil || found != (kind != "success") {
				t.Fatal(found, e)
			}
			if found {
				if intent.ContainerID != id {
					t.Fatal(intent)
				}
				raw, _ := os.ReadFile(f.c.recovery.gate)
				if !strings.Contains(string(raw), "portfolio_runtime_unknown") || strings.Contains(string(raw), "PRIVATE_UNKNOWN") {
					t.Fatal("unknown terminal not safely retained")
				}
			}
		})
	}
}

func TestRuntimeCommandClearsOnlyAnExplicitPreSubmissionFailure(t *testing.T) {
	for _, kind := range []string{"not_submitted", "zero_exit", "attempted", "killed", "transport"} {
		t.Run(kind, func(t *testing.T) {
			f := newDecisionFixture(t)
			id := strings.Repeat("c", 64)
			f.c.cfg.Runner = recoveryTestRunner(func(_ context.Context, cmd Command) (CommandResult, error) {
				if cmd.Name == "docker" && cmd.Args[0] == "inspect" {
					return CommandResult{Stdout: []byte(id)}, nil
				}
				terminal := map[string]any{"status": "rejected", "code": "entry_quote_unavailable", "order_submission_attempted": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
				if kind == "attempted" {
					terminal["order_submission_attempted"] = true
				}
				r := recoveryTestObject(terminal)
				r.ExitCode = 1
				switch kind {
				case "zero_exit":
					r.ExitCode = 0
				case "killed":
					r.ExitCode = -1
				case "transport":
					return r, fail("control_command_timeout")
				}
				return r, nil
			})
			cmd := Command{Name: "docker", Args: []string{"exec", f.c.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-portfolio", "open-daily"}, Timeout: time.Minute}
			_, err := f.c.runTrackedRuntime(context.Background(), "open-daily", cmd)
			_, _, found, e := runtimeCommandObservation(f.c.runtimeCommandPath())
			if e != nil || err == nil {
				t.Fatal(err, e)
			}
			if kind == "not_submitted" {
				if safeReason(err, "") != "portfolio_open_not_submitted" || found || recoveryExists(f.c.recovery.gate) {
					t.Fatalf("pre-submission failure became unknown: err=%v intent=%v", err, found)
				}
				return
			}
			raw, _ := os.ReadFile(f.c.recovery.gate)
			if safeReason(err, "") != "runtime_command_terminal_unknown" || !found || !strings.Contains(string(raw), "portfolio_runtime_unknown") {
				t.Fatalf("%s must stay unknown: err=%v intent=%v", kind, err, found)
			}
		})
	}
}

func TestSafetyCannotClearGateAfterProducerDiesBeforeRuntimeReply(t *testing.T) {
	f := newDecisionFixture(t)
	f.c.cfg.Runner = recoveryTestRunner(func(_ context.Context, cmd Command) (CommandResult, error) {
		return CommandResult{Stdout: []byte(strings.Repeat("d", 64))}, nil
	})
	_, _, _, err := f.c.beginRuntimeCommand(context.Background(), "open")
	if err != nil {
		t.Fatal(err)
	}
	// Simulate the Host dying after durable intent publication. No Host mutex
	// survives; the container process still has no observed terminal response.
	gate, err := f.c.beginSafetyGate()
	if err != nil {
		t.Fatal(err)
	}
	if err = f.c.finishSafetyGate(context.Background(), gate); safeReason(err, "") != "runtime_command_terminal_unknown" {
		t.Fatal(err)
	}
	if !recoveryExists(f.c.recovery.gate) || !recoveryExists(f.c.runtimeCommandPath()) {
		t.Fatal("unknown child was mistaken for an empty Host lock")
	}
}

func TestRuntimeCommandNeverOverwritesForeignIntent(t *testing.T) {
	f := newDecisionFixture(t)
	f.write(f.c.runtimeCommandPath(), []byte("foreign pending operation"))
	f.c.cfg.Runner = recoveryTestRunner(func(_ context.Context, cmd Command) (CommandResult, error) {
		if cmd.Args[0] != "inspect" {
			t.Fatal("pending operation replayed")
		}
		return CommandResult{Stdout: []byte(strings.Repeat("e", 64))}, nil
	})
	if _, _, _, err := f.c.beginRuntimeCommand(context.Background(), "open-daily"); err == nil {
		t.Fatal("foreign intent replaced")
	}
	raw, _ := os.ReadFile(f.c.runtimeCommandPath())
	if string(raw) != "foreign pending operation" {
		t.Fatal("foreign bytes changed")
	}
}
