package papercontrol

import (
	"context"
	"encoding/base64"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
)

type noContextFixture struct {
	*recoveryFixture
	program                                                          string
	container                                                        string
	statusRelease, statusProgram, reconcileRelease, reconcileProgram string
	reconcileHeld, watchdogFail                                      bool
	statusChange, reconcileChange                                    recoveryObject
	hook                                                             func(Command) (CommandResult, bool)
}

var noContextLegacyMtime = time.Date(2026, 10, 19, 11, 35, 31, 0, time.FixedZone("Asia/Taipei", 8*3600))

// newNoContextFixture reproduces the production state: the retired Bash host
// left an empty Gate and deleted the Portfolio Context; timers are paused.
func newNoContextFixture(t *testing.T) *noContextFixture {
	t.Helper()
	f := newRecoveryFixture(t)
	f.now = time.Date(2026, 10, 19, 19, 20, 0, 0, f.now.Location())
	for _, path := range []string{f.r.contextPath, f.r.brokerContext} {
		if err := os.Remove(path); err != nil {
			t.Fatal(err)
		}
	}
	f.r.cfg.Configuration = map[string]string{"runtime_state_dir": filepath.Join(f.r.cfg.Root, "mirror")}
	f.write("host/RECOVERY_REQUIRES_RECONCILIATION", nil)
	if err := os.Chtimes(f.r.gate, noContextLegacyMtime, noContextLegacyMtime); err != nil {
		t.Fatal(err)
	}
	program, err := recoveryDigest(f.r.containerPath("/opt/aiql/workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json"))
	if err != nil {
		t.Fatal(err)
	}
	n := &noContextFixture{recoveryFixture: f, program: program, container: strings.Repeat("e", 64), statusRelease: "fixture-release", statusProgram: program, reconcileRelease: "fixture-release", reconcileProgram: program}
	f.override = n.run
	return n
}
func (n *noContextFixture) run(c Command) (CommandResult, bool) {
	if n.hook != nil {
		if v, ok := n.hook(c); ok {
			return v, true
		}
	}
	text := strings.Join(c.Args, " ")
	if c.Name == "docker" && len(c.Args) > 2 && c.Args[0] == "inspect" && c.Args[2] == "{{.Id}}|{{.State.Running}}" {
		return CommandResult{Stdout: []byte(n.container + "|true")}, true
	}
	if c.Name == "systemctl" && strings.Join(c.Args, " ") == "start aiql-watchdog.timer" {
		if n.watchdogFail {
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, true
		}
		return CommandResult{}, true
	}
	if strings.Contains(text, "paper-portfolio status") {
		status := recoveryObject{"status": "observed", "release_id": n.statusRelease, "program_sha256": n.statusProgram, "pending_order": n.pending, "day_lane_flat": !n.dayHeld, "multi_day_held": n.multiHeld, "simulation": true, "live_effect": "none"}
		for k, v := range n.statusChange {
			status[k] = v
		}
		return recoveryTestObject(status), true
	}
	if strings.Contains(text, "paper-portfolio reconcile") {
		if n.reconcileFail {
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, true
		}
		reconciled := recoveryObject{"status": "reconciled", "release_id": n.reconcileRelease, "program_sha256": n.reconcileProgram, "pending_order": n.reconcileHeld, "day_lane_flat": true, "multi_day_held": false, "simulation": true, "live_effect": "none"}
		for k, v := range n.reconcileChange {
			reconciled[k] = v
		}
		return recoveryTestObject(reconciled), true
	}
	return CommandResult{}, false
}
func (n *noContextFixture) stamp() recoveryObject {
	n.t.Helper()
	stamp, err := n.r.gateObservation()
	if err != nil || stamp == nil {
		n.t.Fatal("gate unavailable", err)
	}
	return recoveryObject{"mtime_ns": stamp.ModNS, "size": stamp.Size, "sha256": stamp.SHA, "identity": stamp.Identity}
}
func (n *noContextFixture) encode(mode string, changes recoveryObject) string {
	n.t.Helper()
	body := recoveryObject{"portfolio_recovery_schema_version": 1, "mode": mode, "release_id": "fixture-release", "program_sha256": n.program, "image_digest": n.image, "issued_at": n.now.Add(-10 * time.Second).Format(time.RFC3339Nano), "expires_at": n.now.Add(5 * time.Minute).Format(time.RFC3339Nano)}
	if mode == "complete-no-context" && recoveryExists(n.r.gate) {
		body["gate"] = n.stamp()
	}
	for k, v := range changes {
		if v == nil {
			delete(body, k)
		} else {
			body[k] = v
		}
	}
	return base64.RawURLEncoding.EncodeToString(recoveryCanonical(body))
}
func (n *noContextFixture) count(fragment string) int {
	found := 0
	for _, c := range n.calls {
		if strings.Contains(strings.Join(append([]string{c.Name}, c.Args...), " "), fragment) {
			found++
		}
	}
	return found
}

// assertUntouched proves no timer, unit, Context, Broker/market context or
// Live mutation happened. Unexpected commands already fail the fixture.
func (n *noContextFixture) assertUntouched(watchdog bool) {
	n.t.Helper()
	for _, c := range n.calls {
		if c.Name != "systemctl" || recoveryHas([]string{"show", "is-active"}, c.Args[0]) {
			continue
		}
		if !watchdog || strings.Join(c.Args, " ") != "start aiql-watchdog.timer" {
			n.t.Fatalf("unexpected unit mutation: %v", c.Args)
		}
	}
	mirror := n.r.cfg.Configuration["runtime_state_dir"]
	for _, path := range []string{n.r.contextPath, n.r.brokerContext, filepath.Join(n.r.paper, "runtime", deploymentContexts[1]), filepath.Join(mirror, deploymentContexts[0]), filepath.Join(mirror, deploymentContexts[1]), filepath.Join(n.r.paper, "workspace/automation/agent-paper-market-context.json")} {
		if recoveryExists(path) {
			n.t.Fatal("context written", path)
		}
	}
	for name, held := range n.locks.held {
		if held != 0 {
			n.t.Fatal("lock left held", name)
		}
	}
	n.assertClean()
}

func TestRecoveryNoContextVerifyRetainsTheLegacyGate(t *testing.T) {
	for _, candidate := range []string{"absent", "matched"} {
		t.Run(candidate, func(t *testing.T) {
			n := newNoContextFixture(t)
			if candidate == "matched" {
				n.write("daily-candidates/fixture-release/prepared.json", recoveryCanonical(recoveryObject{"portfolio_program_reference": recoveryObject{"path": "workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json", "sha256": n.program}}))
			}
			before, _ := n.r.gateObservation()
			n.before = func(c Command) {
				text := strings.Join(c.Args, " ")
				if strings.Contains(text, "simulation-snapshot") || strings.Contains(text, "paper-portfolio reconcile") {
					if !n.locks.Owned(filepath.Join(n.r.host, "control.lock")) || !n.locks.Owned(filepath.Join(n.r.host, "portfolio-runtime.lock")) {
						t.Fatal("observation without control and runtime locks")
					}
					if n.locks.Owned(filepath.Join(n.r.host, "agent-paper-safety.lock")) {
						t.Fatal("network request holds the safety lock")
					}
				}
			}
			result, err := n.r.Execute(context.Background(), n.encode("verify-no-context", nil))
			if err != nil {
				t.Fatal(err)
			}
			gate := recoveryMap(result["gate"])
			if result["status"] != "verified_no_context_gate_retained" || result["gate_present"] != true || result["candidate_binding"] != candidate || result["reconciled"] != true || result["timers_enabled_active"] != false || result["orders_submitted"] != 0 || result["transaction_authority"] != false || result["simulation"] != true || result["production_accessed"] != false || result["live_effect"] != "none" || result["release_id"] != "fixture-release" || result["program_sha256"] != n.program || result["image_digest"] != n.image || result["orders_verified"] != true {
				t.Fatal(result)
			}
			if gate["mtime_ns"] != before.ModNS || gate["size"] != int64(0) || gate["sha256"] != before.SHA || gate["identity"] != before.Identity || result["gate_mtime"] != "2026-10-19T11:35:31+08:00" {
				t.Fatal(gate, result["gate_mtime"])
			}
			for _, key := range snapshotCountKeys {
				if result[key] != int64(0) {
					t.Fatal(key, result[key])
				}
			}
			if result["pending_order"] != false || result["day_lane_flat"] != true || result["multi_day_held"] != false || result["stale_broker_context_present"] != false {
				t.Fatal(result)
			}
			after, _ := n.r.gateObservation()
			if !recoveryGateEqual(before, after) {
				t.Fatal("verify changed the Gate")
			}
			if n.count("simulation-snapshot") != 2 || n.count("paper-portfolio reconcile") != 1 {
				t.Fatal("expected two snapshots and one reconcile")
			}
			n.assertUntouched(false)
		})
	}
}

func TestRecoveryNoContextCompleteRemovesOnlyTheLegacyGate(t *testing.T) {
	for _, watchdogFail := range []bool{false, true} {
		t.Run(map[bool]string{false: "watchdog", true: "watchdog_failed"}[watchdogFail], func(t *testing.T) {
			n := newNoContextFixture(t)
			verified, err := n.r.Execute(context.Background(), n.encode("verify-no-context", nil))
			if err != nil {
				t.Fatal(err)
			}
			// The Owner copies the reported stamp; it crosses JSON exactly once.
			copied, err := recoveryJSON(recoveryCanonical(verified))
			if err != nil {
				t.Fatal(err)
			}
			n.calls = nil
			n.watchdogFail = watchdogFail
			snapshots := 0
			n.before = func(c Command) {
				text := strings.Join(c.Args, " ")
				if strings.Contains(text, "simulation-snapshot") {
					snapshots++
				}
				if strings.Contains(text, "paper-portfolio reconcile") {
					if snapshots != 1 || !recoveryExists(n.r.gate) {
						t.Fatal("reconcile must follow one flat snapshot with the Gate retained")
					}
					want := []string{"--task-context", "/opt/aiql/workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json", "--trading-date", "2026-10-02"}
					if strings.Join(c.Args[len(c.Args)-4:], " ") != strings.Join(want, " ") {
						t.Fatal("reconcile binding", c.Args)
					}
				}
				if c.Name == "systemctl" && c.Args[0] == "start" {
					if recoveryExists(n.r.gate) || snapshots != 2 {
						t.Fatal("watchdog started before the Gate was removed")
					}
					for name, held := range n.locks.held {
						if held != 0 {
							t.Fatal("watchdog started under lock", name)
						}
					}
				}
			}
			result, err := n.r.Execute(context.Background(), n.encode("complete-no-context", recoveryObject{"gate": copied["gate"]}))
			if err != nil {
				t.Fatal(err)
			}
			if result["status"] != "recovery_completed_paused_no_context" || result["gate_present"] != false || result["gate_removed"] != true || result["watchdog_started"] != !watchdogFail || result["reconciled"] != true || result["timers_enabled_active"] != false || result["orders_submitted"] != 0 || result["transaction_authority"] != false || result["simulation"] != true || result["live_effect"] != "none" || result["position_count"] != int64(0) {
				t.Fatal(result)
			}
			if watchdogFail != (result["watchdog_error"] == "watchdog_restore_failed") {
				t.Fatal(result)
			}
			if recoveryExists(n.r.gate) || snapshots != 2 || n.count("paper-portfolio reconcile") != 1 || n.count("start aiql-watchdog.timer") != 1 {
				t.Fatal("complete did not run exactly the bounded sequence")
			}
			n.assertUntouched(true)
		})
	}
}

func TestRecoveryNoContextNotFlatRetainsGate(t *testing.T) {
	for _, tc := range []struct {
		name     string
		setup    func(*noContextFixture)
		complete string
	}{
		{"position", func(n *noContextFixture) { n.positions = 1 }, "broker_not_flat_or_orders_unknown"},
		{"active_order", func(n *noContextFixture) { n.activeOrders = 1 }, "broker_not_flat_or_orders_unknown"},
		{"unknown_order", func(n *noContextFixture) { n.unknown = 1 }, "broker_not_flat_or_orders_unknown"},
		{"pending_order", func(n *noContextFixture) { n.pending = true }, "portfolio_ledger_not_flat"},
		{"day_held", func(n *noContextFixture) { n.dayHeld = true }, "portfolio_ledger_not_flat"},
		{"multi_day_held", func(n *noContextFixture) { n.multiHeld = true }, "portfolio_ledger_not_flat"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			n := newNoContextFixture(t)
			tc.setup(n)
			before, _ := n.r.gateObservation()
			result, err := n.r.Execute(context.Background(), n.encode("verify-no-context", nil))
			if err != nil || result["status"] != "not_flat_gate_retained" || result["gate_present"] != true || result["timers_enabled_active"] != false || result["orders_submitted"] != 0 || result["transaction_authority"] != false || result["live_effect"] != "none" {
				t.Fatal(result, err)
			}
			if result["position_count"] != int64(n.positions) || result["active_order_count"] != int64(n.activeOrders) || result["unknown_order_count"] != int64(n.unknown) || result["pending_order"] != n.pending || result["day_lane_flat"] != !n.dayHeld || result["multi_day_held"] != n.multiHeld {
				t.Fatal(result)
			}
			_, err = n.r.Execute(context.Background(), n.encode("complete-no-context", nil))
			recoveryWantCode(t, err, tc.complete)
			after, _ := n.r.gateObservation()
			if !recoveryGateEqual(before, after) || n.count("paper-portfolio reconcile") != 0 {
				t.Fatal("not-flat state reconciled or changed the Gate")
			}
			n.assertUntouched(false)
		})
	}
}

func TestRecoveryNoContextReturnsTheSnapshotErrorUnchanged(t *testing.T) {
	for _, mode := range []string{"verify-no-context", "complete-no-context"} {
		t.Run(mode, func(t *testing.T) {
			n := newNoContextFixture(t)
			n.brokerFailure = &Failure{Code: "broker_timeout", Details: map[string]any{"failure_stage": "positions_read", "failure_kind": "timeout", "message": "PRIVATE_SECRET"}}
			_, err := n.r.Execute(context.Background(), n.encode(mode, nil))
			recoveryWantCode(t, err, "broker_timeout")
			public := PublicError(err, nil)
			if public.Details["failure_stage"] != "positions_read" || strings.Contains(string(recoveryCanonical(public)), "PRIVATE") {
				t.Fatal(public)
			}
			if !recoveryExists(n.r.gate) {
				t.Fatal("gate removed")
			}
			n.assertUntouched(false)
			n.brokerFailure = nil
			n.brokerTimeout = true
			_, err = n.r.Execute(context.Background(), n.encode(mode, nil))
			recoveryWantCode(t, err, "broker_snapshot_failed")
		})
	}
}

// Each refusal names the stage it must stop at, so a later re-check that
// returns the same code cannot hide a missing earlier check.
const (
	noContextReachNone      = iota // refused before any command ran
	noContextReachHost             // refused by host checks before any Broker snapshot
	noContextReachReconcile        // refused after the first snapshot and the reconcile
	noContextReachFinal            // refused after the second snapshot
)

func TestRecoveryNoContextRefusesUnsafeOrDriftingState(t *testing.T) {
	other := strings.Replace(recoveryTestImage, strings.Repeat("a", 64), strings.Repeat("c", 64), 1)
	onReconcile := func(n *noContextFixture, change func()) {
		n.before = func(c Command) {
			if strings.Contains(strings.Join(c.Args, " "), "paper-portfolio reconcile") {
				change()
			}
		}
	}
	onSecondSnapshot := func(n *noContextFixture, change func()) {
		snapshots := 0
		n.before = func(c Command) {
			if strings.Contains(strings.Join(c.Args, " "), "simulation-snapshot") {
				if snapshots++; snapshots == 2 {
					change()
				}
			}
		}
	}
	underSafetyLock := func(n *noContextFixture, change func()) {
		changed := false
		n.before = func(c Command) {
			if !changed && n.locks.Owned(filepath.Join(n.r.host, "agent-paper-safety.lock")) {
				changed = true
				change()
			}
		}
	}
	touch := func(n *noContextFixture, at time.Time) {
		if err := os.Chtimes(n.r.gate, at, at); err != nil {
			n.t.Fatal(err)
		}
	}
	cases := []struct {
		name  string
		setup func(*noContextFixture)
		code  string
		gate  bool
		reach int
	}{
		{"runtime_context_empty", func(n *noContextFixture) { n.write("paper/runtime/agent-paper-runtime-context.json", nil) }, "portfolio_context_present", true, noContextReachNone},
		{"runtime_trial_context", func(n *noContextFixture) {
			n.write("paper/runtime/qualified-single-day-paper-trial-runtime-context.json", []byte(`{}`))
		}, "portfolio_context_present", true, noContextReachNone},
		{"mirror_context", func(n *noContextFixture) { n.write("mirror/agent-paper-runtime-context.json", nil) }, "portfolio_context_present", true, noContextReachNone},
		{"mirror_trial_context", func(n *noContextFixture) {
			n.write("mirror/qualified-single-day-paper-trial-runtime-context.json", nil)
		}, "portfolio_context_present", true, noContextReachNone},
		{"stale_broker_context", func(n *noContextFixture) {
			n.write("paper/workspace/automation/agent-paper-broker-context.json", []byte(`{}`))
		}, "paper_stale_context_present", true, noContextReachNone},
		{"stale_market_context", func(n *noContextFixture) {
			n.write("paper/workspace/automation/agent-paper-market-context.json", nil)
		}, "paper_stale_context_present", true, noContextReachNone},
		{"switch_pending", func(n *noContextFixture) { n.write("host/paper-switch.pending.json", []byte(`{}`)) }, "paper_other_operation_pending", true, noContextReachNone},
		{"repair_pending", func(n *noContextFixture) { n.write("host/portfolio-repair.pending.json", []byte(`{}`)) }, "paper_other_operation_pending", true, noContextReachNone},
		{"install_pending", func(n *noContextFixture) { n.write("host/host-control-install.pending.json", []byte(`{}`)) }, "paper_other_operation_pending", true, noContextReachNone},
		{"runtime_command_pending", func(n *noContextFixture) { n.write("host/runtime-command.pending.json", []byte(`{}`)) }, "runtime_terminal_unknown", true, noContextReachNone},
		{"resume_gate_staging", func(n *noContextFixture) {
			n.write("host/portfolio-resume-"+strings.Repeat("a", 32)+".pending", nil)
		}, "paper_other_operation_pending", true, noContextReachNone},
		{"control_context_pending", func(n *noContextFixture) {
			n.write("paper/runtime/agent-paper-control-context.pending.json", nil)
		}, "paper_control_context_busy", true, noContextReachNone},
		{"trial_control_context_pending", func(n *noContextFixture) {
			n.write("paper/runtime/qualified-single-day-paper-trial-control-context.pending.json", nil)
		}, "paper_control_context_busy", true, noContextReachNone},
		{"selector_pending", func(n *noContextFixture) { n.write("paper/runtime/selector.pending.json", nil) }, "paper_other_operation_pending", true, noContextReachNone},
		// Markers the retired Bash host removed only from a trap.
		{"bash_control_envelope_pending", func(n *noContextFixture) { n.write("paper/runtime/agent-paper-control.pending.json", nil) }, "paper_unknown_pending_marker", true, noContextReachNone},
		{"bash_trial_context_pending", func(n *noContextFixture) {
			n.write("paper/runtime/qualified-single-day-paper-trial-context.pending.json", nil)
		}, "paper_unknown_pending_marker", true, noContextReachNone},
		{"bash_replay_decision_pending", func(n *noContextFixture) {
			n.write("paper/runtime/agent-paper-replay-decision.pending.json", nil)
		}, "paper_unknown_pending_marker", true, noContextReachNone},
		{"bash_mirror_trial_pending", func(n *noContextFixture) {
			n.write("mirror/qualified-single-day-paper-trial-runtime-context.json.pending", nil)
		}, "paper_unknown_pending_marker", true, noContextReachNone},
		{"bash_rehearsal_signal_pending", func(n *noContextFixture) {
			n.write("paper/workspace/automation/portfolio-rehearsal-signal.pending.json", nil)
		}, "paper_unknown_pending_marker", true, noContextReachNone},
		{"host_write_staging", func(n *noContextFixture) { n.write("host/portfolio-repair.0123abcd.pending", nil) }, "paper_unknown_pending_marker", true, noContextReachNone},
		{"bash_marker_appears_during_reconcile", func(n *noContextFixture) {
			onReconcile(n, func() { n.write("paper/runtime/agent-paper-control.pending.json", nil) })
		}, "paper_unknown_pending_marker", true, noContextReachFinal},
		{"gate_missing", func(n *noContextFixture) { _ = os.Remove(n.r.gate) }, "recovery_gate_missing", false, noContextReachNone},
		{"gate_not_empty", func(n *noContextFixture) {
			n.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("pause"))
			touch(n, noContextLegacyMtime)
		}, "recovery_gate_not_empty", true, noContextReachNone},
		{"gate_before_earliest", func(n *noContextFixture) { touch(n, legacyGateEarliest.Add(-time.Second)) }, "recovery_gate_not_legacy", true, noContextReachNone},
		{"gate_at_cutoff", func(n *noContextFixture) { touch(n, legacyGateCutoff) }, "recovery_gate_not_legacy", true, noContextReachNone},
		{"gate_after_cutoff", func(n *noContextFixture) { touch(n, legacyGateCutoff.Add(time.Hour)) }, "recovery_gate_not_legacy", true, noContextReachNone},
		{"gate_unreadable", func(n *noContextFixture) {
			_ = os.Remove(n.r.gate)
			_ = os.Mkdir(n.r.gate, 0700)
		}, "safety_gate_unreadable", true, noContextReachNone},
		{"gate_touched_during_reconcile", func(n *noContextFixture) {
			onReconcile(n, func() { touch(n, noContextLegacyMtime.Add(time.Second)) })
		}, "safety_gate_changed", true, noContextReachFinal},
		{"gate_removed_during_reconcile", func(n *noContextFixture) {
			onReconcile(n, func() { _ = os.Remove(n.r.gate) })
		}, "safety_gate_changed", false, noContextReachFinal},
		{"timers_not_paused", func(n *noContextFixture) { n.active = true }, "portfolio_timers_not_paused", true, noContextReachHost},
		{"trial_timers_active", func(n *noContextFixture) { n.trial = true }, "portfolio_timers_not_paused", true, noContextReachHost},
		{"service_busy", func(n *noContextFixture) { n.trialQueued = true }, "portfolio_service_not_idle", true, noContextReachHost},
		{"service_changed", func(n *noContextFixture) { n.changeSnapshot = true }, "portfolio_service_changed", true, noContextReachFinal},
		{"paper_current_mismatch", func(n *noContextFixture) { n.write("deployments/paper.current", []byte(other)) }, "portfolio_image_invalid", true, noContextReachNone},
		{"paper_current_invalid", func(n *noContextFixture) { n.write("deployments/paper.current", []byte("latest")) }, "portfolio_image_invalid", true, noContextReachNone},
		{"paper_image_drift", func(n *noContextFixture) {
			n.hook = func(c Command) (CommandResult, bool) {
				if c.Name == "docker" && len(c.Args) > 2 && c.Args[0] == "inspect" && strings.Contains(c.Args[2], "Health") {
					return CommandResult{Stdout: []byte("running|healthy|" + other)}, true
				}
				return CommandResult{}, false
			}
		}, "paper_not_healthy_exact_image", true, noContextReachHost},
		{"live_running", func(n *noContextFixture) {
			n.hook = func(c Command) (CommandResult, bool) {
				if c.Name == "docker" && c.Args[len(c.Args)-1] == "aiql-live" {
					return CommandResult{Stdout: []byte("running")}, true
				}
				return CommandResult{}, false
			}
		}, "live_not_stopped", true, noContextReachHost},
		{"broker_inactive", func(n *noContextFixture) {
			n.hook = func(c Command) (CommandResult, bool) {
				if c.Name == "systemctl" && c.Args[0] == "is-active" {
					return CommandResult{Stdout: []byte("inactive")}, true
				}
				return CommandResult{}, false
			}
		}, "broker_not_active", true, noContextReachHost},
		{"broker_image_mismatch", func(n *noContextFixture) {
			n.hook = func(c Command) (CommandResult, bool) {
				if c.Name == "readlink" {
					return CommandResult{Stdout: []byte("/opt/aiql/host-broker/releases/" + strings.Repeat("c", 64))}, true
				}
				return CommandResult{}, false
			}
		}, "broker_image_mismatch", true, noContextReachHost},
		{"broker_socket_missing", func(n *noContextFixture) {
			n.hook = func(c Command) (CommandResult, bool) {
				if strings.Contains(strings.Join(c.Args, " "), " test -S ") {
					return CommandResult{ExitCode: 1}, true
				}
				return CommandResult{}, false
			}
		}, "broker_socket_unavailable", true, noContextReachHost},
		{"program_missing", func(n *noContextFixture) {
			_ = os.Remove(n.r.containerPath("/opt/aiql/workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json"))
		}, "portfolio_program_invalid", true, noContextReachHost},
		{"program_changed", func(n *noContextFixture) {
			n.write("paper/workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json", []byte(`{"task_id":"other"}`))
		}, "portfolio_program_invalid", true, noContextReachHost},
		{"candidate_mismatch", func(n *noContextFixture) {
			n.write("daily-candidates/fixture-release/prepared.json", recoveryCanonical(recoveryObject{"portfolio_program_reference": recoveryObject{"sha256": strings.Repeat("d", 64)}}))
		}, "portfolio_program_unbound", true, noContextReachHost},
		{"candidate_unreadable", func(n *noContextFixture) { n.write("daily-candidates/fixture-release/prepared.json", nil) }, "portfolio_program_unbound", true, noContextReachHost},
		{"status_program_mismatch", func(n *noContextFixture) { n.statusProgram = strings.Repeat("d", 64) }, "portfolio_program_invalid", true, noContextReachHost},
		{"status_release_mismatch", func(n *noContextFixture) { n.statusRelease = "other-release" }, "portfolio_program_invalid", true, noContextReachHost},
		{"status_not_initialized", func(n *noContextFixture) { n.statusChange = recoveryObject{"status": "not_initialized"} }, "portfolio_program_invalid", true, noContextReachHost},
		{"status_not_simulation", func(n *noContextFixture) { n.statusChange = recoveryObject{"simulation": false} }, "portfolio_program_invalid", true, noContextReachHost},
		{"status_live_effect", func(n *noContextFixture) { n.statusChange = recoveryObject{"live_effect": "live"} }, "portfolio_program_invalid", true, noContextReachHost},
		{"reconcile_failed", func(n *noContextFixture) { n.reconcileFail = true }, "canonical_reconcile_failed", true, noContextReachReconcile},
		{"reconcile_program_mismatch", func(n *noContextFixture) { n.reconcileProgram = strings.Repeat("d", 64) }, "canonical_reconcile_failed", true, noContextReachReconcile},
		{"reconcile_release_mismatch", func(n *noContextFixture) { n.reconcileRelease = "other-release" }, "canonical_reconcile_failed", true, noContextReachReconcile},
		{"reconcile_status", func(n *noContextFixture) { n.reconcileChange = recoveryObject{"status": "cash"} }, "canonical_reconcile_failed", true, noContextReachReconcile},
		{"reconcile_not_simulation", func(n *noContextFixture) { n.reconcileChange = recoveryObject{"simulation": false} }, "canonical_reconcile_failed", true, noContextReachReconcile},
		{"reconcile_live_effect", func(n *noContextFixture) { n.reconcileChange = recoveryObject{"live_effect": "live"} }, "canonical_reconcile_failed", true, noContextReachReconcile},
		{"reconcile_not_flat", func(n *noContextFixture) { n.reconcileHeld = true }, "portfolio_ledger_not_flat", true, noContextReachReconcile},
		{"second_snapshot_position", func(n *noContextFixture) { onSecondSnapshot(n, func() { n.positions = 1 }) }, "broker_not_flat_or_orders_unknown", true, noContextReachFinal},
		{"second_snapshot_active_order", func(n *noContextFixture) { onSecondSnapshot(n, func() { n.activeOrders = 1 }) }, "broker_not_flat_or_orders_unknown", true, noContextReachFinal},
		{"second_snapshot_unknown_order", func(n *noContextFixture) { onSecondSnapshot(n, func() { n.unknown = 1 }) }, "broker_not_flat_or_orders_unknown", true, noContextReachFinal},
		{"second_snapshot_error", func(n *noContextFixture) {
			onSecondSnapshot(n, func() {
				n.brokerFailure = &Failure{Code: "broker_timeout", Details: map[string]any{"failure_stage": "positions_read"}}
			})
		}, "broker_timeout", true, noContextReachFinal},
		{"stale_final_snapshot", func(n *noContextFixture) {
			snapshots, advanced := 0, false
			n.before = func(c Command) {
				if strings.Contains(strings.Join(c.Args, " "), "simulation-snapshot") {
					snapshots++
				} else if snapshots == 2 && !advanced && c.Name == "systemctl" && c.Args[0] == "show" {
					advanced = true
					n.now = n.now.Add(100 * time.Second)
				}
			}
		}, "broker_snapshot_not_fresh", true, noContextReachFinal},
		{"generation_changed", func(n *noContextFixture) {
			onReconcile(n, func() { n.container = strings.Repeat("f", 64) })
		}, "runtime_generation_changed", true, noContextReachFinal},
		{"request_expired_during_reconcile", func(n *noContextFixture) {
			onReconcile(n, func() { n.now = n.now.Add(6 * time.Minute) })
		}, "portfolio_recovery_request_invalid", true, noContextReachFinal},
		{"context_appears_during_reconcile", func(n *noContextFixture) {
			onReconcile(n, func() { n.write("mirror/agent-paper-runtime-context.json", nil) })
		}, "portfolio_context_present", true, noContextReachFinal},
		{"pending_appears_during_reconcile", func(n *noContextFixture) {
			onReconcile(n, func() { n.write("host/portfolio-repair.pending.json", nil) })
		}, "paper_other_operation_pending", true, noContextReachFinal},
		{"program_changed_during_reconcile", func(n *noContextFixture) {
			onReconcile(n, func() {
				n.write("paper/workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json", []byte(`{"task_id":"other"}`))
			})
		}, "portfolio_binding_changed", true, noContextReachFinal},
		{"image_changed_during_reconcile", func(n *noContextFixture) {
			onReconcile(n, func() { n.write("deployments/paper.current", []byte(other)) })
		}, "portfolio_binding_changed", true, noContextReachFinal},
		{"live_started_during_reconcile", func(n *noContextFixture) {
			onReconcile(n, func() {
				n.hook = func(c Command) (CommandResult, bool) {
					if c.Name == "docker" && c.Args[len(c.Args)-1] == "aiql-live" {
						return CommandResult{Stdout: []byte("running")}, true
					}
					return CommandResult{}, false
				}
			})
		}, "live_not_stopped", true, noContextReachFinal},
		{"timer_enabled_during_reconcile", func(n *noContextFixture) { onReconcile(n, func() { n.active = true }) }, "portfolio_timers_not_paused", true, noContextReachFinal},
		// Changes after the step-15 checks reach only the re-checks under the safety lock.
		{"timer_enabled_under_safety_lock", func(n *noContextFixture) { underSafetyLock(n, func() { n.active = true }) }, "portfolio_timers_not_paused", true, noContextReachFinal},
		{"service_changed_under_safety_lock", func(n *noContextFixture) { underSafetyLock(n, func() { n.invocation = "changed" }) }, "portfolio_service_changed", true, noContextReachFinal},
	}
	wantSnapshots := []int{noContextReachNone: 0, noContextReachHost: 0, noContextReachReconcile: 1, noContextReachFinal: 2}
	for _, tc := range cases {
		for _, mode := range []string{"verify-no-context", "complete-no-context"} {
			if strings.HasPrefix(tc.name, "stale_") && mode == "verify-no-context" {
				continue // verify reports a stale context; see TestRecoveryNoContextVerifyReportsStaleContext.
			}
			t.Run(tc.name+"/"+mode, func(t *testing.T) {
				n := newNoContextFixture(t)
				request := n.encode(mode, nil)
				tc.setup(n)
				before, _ := n.r.gateObservation()
				_, err := n.r.Execute(context.Background(), request)
				recoveryWantCode(t, err, tc.code)
				after, _ := n.r.gateObservation()
				if recoveryExists(n.r.gate) != tc.gate || tc.gate && !strings.HasPrefix(tc.name, "gate_touched") && !recoveryGateEqual(before, after) {
					t.Fatal("refusal changed the Gate")
				}
				if tc.reach == noContextReachNone && len(n.calls) != 0 {
					t.Fatalf("refusal ran %d commands before failing closed", len(n.calls))
				}
				reconciles := 0
				if tc.reach >= noContextReachReconcile {
					reconciles = 1
				}
				if n.count("simulation-snapshot") != wantSnapshots[tc.reach] || n.count("paper-portfolio reconcile") != reconciles {
					t.Fatalf("refused at the wrong stage: %d snapshots, %d reconciles", n.count("simulation-snapshot"), n.count("paper-portfolio reconcile"))
				}
				if n.count("start aiql-watchdog.timer") != 0 {
					t.Fatal("watchdog started on refusal")
				}
				for _, c := range n.calls {
					if c.Name == "systemctl" && !recoveryHas([]string{"show", "is-active"}, c.Args[0]) {
						t.Fatalf("unit mutation on refusal: %v", c.Args)
					}
				}
				n.assertClean()
			})
		}
	}
}

func TestRecoveryNoContextCompleteRequiresTheVerifiedGateStamp(t *testing.T) {
	for _, which := range []string{"touched", "replaced", "identity", "sha256", "size"} {
		t.Run(which, func(t *testing.T) {
			n := newNoContextFixture(t)
			stamp := n.stamp()
			switch which {
			case "touched":
				at := noContextLegacyMtime.Add(-time.Minute)
				if err := os.Chtimes(n.r.gate, at, at); err != nil {
					t.Fatal(err)
				}
			case "replaced":
				// Same name, size, content and mtime: only the file identity differs.
				// The replacement exists beside the original before the rename, so it
				// cannot reuse the original inode.
				if runtime.GOOS == "windows" {
					t.Skip("NTFS tunneling restores the creation time of a reused name; Linux identity uses inode and ctime")
				}
				n.write("host/replacement", nil)
				replacement := filepath.Join(n.r.host, "replacement")
				if err := os.Chtimes(replacement, noContextLegacyMtime, noContextLegacyMtime); err != nil {
					t.Fatal(err)
				}
				if err := os.Rename(replacement, n.r.gate); err != nil {
					t.Fatal(err)
				}
			case "identity", "sha256":
				stamp[which] = strings.Repeat("9", 64)
			case "size":
				stamp["size"] = 1
			}
			_, err := n.r.Execute(context.Background(), n.encode("complete-no-context", recoveryObject{"gate": stamp}))
			recoveryWantCode(t, err, "safety_gate_changed")
			if !recoveryExists(n.r.gate) || n.count("simulation-snapshot") != 0 {
				t.Fatal("mismatched stamp reached the Broker or removed the Gate")
			}
		})
	}
}

func TestRecoveryNoContextRequestValidation(t *testing.T) {
	n := newNoContextFixture(t)
	stamp := n.stamp()
	cases := []struct {
		mode    string
		changes recoveryObject
	}{
		{"verify-no-context", recoveryObject{"release_id": nil}},
		{"verify-no-context", recoveryObject{"extra": true}},
		{"verify-no-context", recoveryObject{"gate": stamp}},
		{"verify-no-context", recoveryObject{"context_sha256": strings.Repeat("a", 64)}},
		{"complete-no-context", recoveryObject{"gate": nil}},
		{"verify-no-context", recoveryObject{"portfolio_recovery_schema_version": 2}},
		{"verify-no-context", recoveryObject{"portfolio_recovery_schema_version": "1"}},
		{"verify-no-context", recoveryObject{"release_id": ".."}},
		{"verify-no-context", recoveryObject{"release_id": "bad/release"}},
		{"verify-no-context", recoveryObject{"program_sha256": "ABC"}},
		{"verify-no-context", recoveryObject{"image_digest": "aiql:latest"}},
		{"verify-no-context", recoveryObject{"expires_at": n.now.Add(-time.Second).Format(time.RFC3339Nano)}},
		{"verify-no-context", recoveryObject{"issued_at": n.now.Add(time.Minute).Format(time.RFC3339Nano)}},
		{"verify-no-context", recoveryObject{"issued_at": n.now.Add(-6 * time.Minute).Format(time.RFC3339Nano), "expires_at": n.now.Add(5 * time.Minute).Format(time.RFC3339Nano)}},
		{"verify-no-context", recoveryObject{"issued_at": "yesterday"}},
		{"complete-no-context", recoveryObject{"gate": "stamp"}},
		{"complete-no-context", recoveryObject{"gate": recoveryObject{"mtime_ns": stamp["mtime_ns"], "size": 0, "sha256": stamp["sha256"]}}},
		{"complete-no-context", recoveryObject{"gate": recoveryObject{"mtime_ns": stamp["mtime_ns"], "size": 0, "sha256": stamp["sha256"], "identity": stamp["identity"], "extra": true}}},
		{"complete-no-context", recoveryObject{"gate": recoveryObject{"mtime_ns": "1", "size": 0, "sha256": stamp["sha256"], "identity": stamp["identity"]}}},
		{"complete-no-context", recoveryObject{"gate": recoveryObject{"mtime_ns": 1.5, "size": 0, "sha256": stamp["sha256"], "identity": stamp["identity"]}}},
		{"complete-no-context", recoveryObject{"gate": recoveryObject{"mtime_ns": stamp["mtime_ns"], "size": 0, "sha256": "x", "identity": stamp["identity"]}}},
		{"complete-no-context", recoveryObject{"gate": recoveryObject{"mtime_ns": stamp["mtime_ns"], "size": 0, "sha256": stamp["sha256"], "identity": ""}}},
	}
	for index, tc := range cases {
		n.calls = nil
		_, err := n.r.Execute(context.Background(), n.encode(tc.mode, tc.changes))
		recoveryWantCode(t, err, "portfolio_recovery_request_invalid")
		if len(n.calls) != 0 || !recoveryExists(n.r.gate) {
			t.Fatal(index, "invalid request reached a command or the Gate")
		}
	}
	// The dispatcher selects the mode from the body; the body must agree.
	_, err := n.r.executeWithoutContext(context.Background(), "complete-no-context", n.encode("verify-no-context", recoveryObject{"gate": stamp}))
	recoveryWantCode(t, err, "portfolio_recovery_request_invalid")
	for _, flag := range []string{"deployment", "completing"} {
		n.r.approvedDeploymentResume, n.r.completingRecovery = flag == "deployment", flag == "completing"
		_, err = n.r.Execute(context.Background(), n.encode("complete-no-context", nil))
		recoveryWantCode(t, err, "recovery_mode_invalid")
	}
	n.r.approvedDeploymentResume, n.r.completingRecovery = false, false
	if len(n.calls) != 0 || !recoveryExists(n.r.gate) {
		t.Fatal("refused mode reached a command or the Gate")
	}
}

func TestRecoveryNoContextLeavesExistingModesUnchanged(t *testing.T) {
	n := newNoContextFixture(t)
	before, _ := n.r.gateObservation()
	_, err := n.r.CompleteRecovery(context.Background())
	recoveryWantCode(t, err, "portfolio_context_unavailable")
	for _, mode := range []string{"verify", "resume"} {
		body := recoveryObject{"portfolio_recovery_schema_version": 1, "mode": mode, "release_id": "fixture-release", "context_sha256": strings.Repeat("a", 64), "program_sha256": n.program, "image_digest": n.image, "issued_at": n.now.Add(-10 * time.Second).Format(time.RFC3339Nano), "expires_at": n.now.Add(5 * time.Minute).Format(time.RFC3339Nano)}
		_, err = n.r.Execute(context.Background(), base64.RawURLEncoding.EncodeToString(recoveryCanonical(body)))
		recoveryWantCode(t, err, "portfolio_context_unavailable")
	}
	after, _ := n.r.gateObservation()
	if !recoveryGateEqual(before, after) || len(n.calls) != 0 {
		t.Fatal("existing modes changed the Gate or ran a command without a Context")
	}
}

// verify only observes, so the stale Broker context an interrupted session
// left must not hide the account state; complete still refuses it.
func TestRecoveryNoContextVerifyReportsStaleContext(t *testing.T) {
	for _, flat := range []bool{true, false} {
		t.Run(map[bool]string{true: "flat", false: "not_flat"}[flat], func(t *testing.T) {
			n := newNoContextFixture(t)
			stale := []byte(`{"task_id":"paper-portfolio-runtime"}`)
			n.write("paper/workspace/automation/agent-paper-broker-context.json", stale)
			if !flat {
				n.positions = 1
			}
			before, _ := n.r.gateObservation()
			result, err := n.r.Execute(context.Background(), n.encode("verify-no-context", nil))
			if err != nil {
				t.Fatal(err)
			}
			want := "verified_no_context_gate_retained"
			if !flat {
				want = "not_flat_gate_retained"
			}
			if result["status"] != want || result["stale_broker_context_present"] != true || result["gate_present"] != true {
				t.Fatal(result)
			}
			if !flat && (result["position_count"] != int64(1) || n.count("paper-portfolio reconcile") != 0) {
				t.Fatal("not-flat verify must report counts without reconciling", result)
			}
			raw, err := os.ReadFile(n.r.brokerContext)
			if err != nil || string(raw) != string(stale) {
				t.Fatal("verify changed the stale Broker context")
			}
			after, _ := n.r.gateObservation()
			if !recoveryGateEqual(before, after) {
				t.Fatal("verify changed the Gate")
			}
		})
	}
	t.Run("removed_during_reconcile", func(t *testing.T) {
		n := newNoContextFixture(t)
		n.write("paper/workspace/automation/agent-paper-broker-context.json", []byte(`{}`))
		n.before = func(c Command) {
			if strings.Contains(strings.Join(c.Args, " "), "paper-portfolio reconcile") {
				_ = os.Remove(n.r.brokerContext)
			}
		}
		_, err := n.r.Execute(context.Background(), n.encode("verify-no-context", nil))
		recoveryWantCode(t, err, "paper_stale_context_changed")
	})
}
