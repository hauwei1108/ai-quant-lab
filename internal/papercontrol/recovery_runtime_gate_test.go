package papercontrol

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func runtimeGenerationFixture(t *testing.T, oldState string, same, commandOnly bool) *recoveryFixture {
	f := newRecoveryFixture(t)
	oldID, currentID := strings.Repeat("a", 64), strings.Repeat("b", 64)
	if same {
		currentID = oldID
	}
	marker := recoveryObject{"schema_version": 1, "invocation_id": strings.Repeat("d", 32), "container_id": oldID, "action": "open", "issued_at": f.now.Format(time.RFC3339Nano)}
	f.write("host/runtime-command.pending.json", recoveryCanonical(marker))
	if !commandOnly {
		record, err := RuntimeUnknownGateRecord(oldID, "result_unknown", f.now)
		if err != nil {
			t.Fatal(err)
		}
		f.write("host/RECOVERY_REQUIRES_RECONCILIATION", append([]byte("go_paper_safety_in_progress\n"), record...))
	}
	f.override = func(c Command) (CommandResult, bool) {
		if c.Name == "docker" && len(c.Args) > 2 && c.Args[0] == "inspect" && c.Args[1] == "--format" && c.Args[2] == "{{.Id}}|{{.State.Running}}" {
			return CommandResult{Stdout: []byte(currentID + "|true")}, true
		}
		if c.Name == "docker" && len(c.Args) > 0 && c.Args[0] == "ps" {
			if oldState == "query_error" {
				return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE transport failed")}, true
			}
			raw := ""
			if oldState != "" {
				raw = oldID + "|" + oldState
			}
			return CommandResult{Stdout: []byte(raw)}, true
		}
		return CommandResult{}, false
	}
	return f
}
func TestRecoveryRuntimeUnknownRequiresReplacedAndTerminatedContainer(t *testing.T) {
	for _, tc := range []struct {
		state         string
		same, allowed bool
	}{{"", true, false}, {"running", false, false}, {"paused", false, false}, {"restarting", false, false}, {"query_error", false, false}, {"", false, true}, {"exited", false, true}, {"dead", false, true}, {"created", false, true}} {
		for _, commandOnly := range []bool{false, true} {
			t.Run(fmt.Sprintf("%s/%t/%t", tc.state, tc.same, commandOnly), func(t *testing.T) {
				f := runtimeGenerationFixture(t, tc.state, tc.same, commandOnly)
				result, err := f.r.Execute(context.Background(), f.request("resume", nil))
				if tc.allowed {
					if err != nil || result["status"] != "portfolio_resumed" || recoveryExists(f.r.gate) || recoveryExists(filepath.Join(f.r.host, "runtime-command.pending.json")) {
						t.Fatal(result, err)
					}
				} else {
					if err == nil || f.active || !recoveryExists(filepath.Join(f.r.host, "runtime-command.pending.json")) {
						t.Fatal("unsafe resume", result, err)
					}
					for _, c := range f.calls {
						if strings.Contains(strings.Join(c.Args, " "), "simulation-snapshot") {
							t.Fatal("flat snapshot substituted for container terminal proof")
						}
					}
				}
				f.assertClean()
			})
		}
	}
}
func TestRecoveryRuntimeMarkerNeverPromotesForeignGateToOwned(t *testing.T) {
	for _, prefix := range []string{"", " \n", "human_pause\n", "arbitrary foreign gate\n"} {
		t.Run(fmt.Sprintf("%q", prefix), func(t *testing.T) {
			f := runtimeGenerationFixture(t, "", false, true)
			f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte(prefix))
			before, _ := os.ReadFile(f.r.gate)
			_, err := f.r.Execute(context.Background(), f.request("resume", nil))
			recoveryWantCode(t, err, "recovery_gate_present")
			after, _ := os.ReadFile(f.r.gate)
			if string(before) != string(after) || !recoveryExists(filepath.Join(f.r.host, "runtime-command.pending.json")) {
				t.Fatal("foreign gate or marker removed")
			}
			f.assertNoToggle()
		})
	}
}
func TestRecoveryRuntimeCommandCASRejectsChangeAndLateAppearance(t *testing.T) {
	for _, when := range []string{"snapshot", "enable", "late"} {
		t.Run(when, func(t *testing.T) {
			f := runtimeGenerationFixture(t, "", false, false)
			if when == "late" {
				_ = os.Remove(filepath.Join(f.r.host, "runtime-command.pending.json"))
				_ = os.Remove(f.r.gate)
			}
			changed := false
			f.before = func(c Command) {
				match := when == "snapshot" && strings.Contains(strings.Join(c.Args, " "), "simulation-snapshot") || (when == "enable" || when == "late") && c.Name == "systemctl" && c.Args[0] == "enable"
				if match && !changed {
					changed = true
					f.write("host/runtime-command.pending.json", recoveryCanonical(recoveryObject{"schema_version": 1, "invocation_id": strings.Repeat("e", 32), "container_id": strings.Repeat("f", 64), "action": "open-daily", "issued_at": f.now.Format(time.RFC3339Nano)}))
				}
			}
			_, err := f.r.Execute(context.Background(), f.request("resume", nil))
			if err == nil || f.active || !recoveryExists(f.r.gate) || !recoveryExists(filepath.Join(f.r.host, "runtime-command.pending.json")) {
				t.Fatal("marker CAS bypassed", when, err)
			}
		})
	}
}
func TestRuntimeUnknownResumePrefixRequiresFullOwnedIntentIdentity(t *testing.T) {
	f := newRecoveryFixture(t)
	binding, _, err := f.r.bindings(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	record, _ := RuntimeUnknownGateRecord(strings.Repeat("a", 64), "command_timeout", f.now)
	for _, field := range []string{"nonce", "owned_stamp_ns"} {
		prefix := recoveryObject{"purpose": "portfolio_resume_intent", "nonce": strings.Repeat("b", 32), "owned_stamp_ns": f.now.UnixNano()}
		for _, key := range repairBindingKeys {
			prefix[key] = binding[key]
		}
		if field == "nonce" {
			prefix[field] = "invalid"
		} else {
			prefix[field] = -1
		}
		raw := append(recoveryCanonical(prefix), record...)
		if _, _, err := parseRuntimeUnknownGate(raw, binding); err == nil {
			t.Fatal("invalid owned prefix accepted", field)
		}
	}
}

func TestRecoveryReadSurfacesNeverCallPendingRuntimeSafe(t *testing.T) {
	for _, mode := range []string{"inspect", "verify", "observe"} {
		for _, raw := range [][]byte{[]byte("invalid marker"), recoveryCanonical(recoveryObject{"schema_version": 1, "invocation_id": strings.Repeat("d", 32), "container_id": strings.Repeat("a", 64), "action": "open", "issued_at": "2026-10-01T19:20:00+08:00"})} {
			t.Run(mode+string(raw[:3]), func(t *testing.T) {
				f := newRecoveryFixture(t)
				f.write("host/runtime-command.pending.json", raw)
				var result RecoveryResult
				var err error
				switch mode {
				case "inspect":
					result, err = f.r.Inspect(context.Background())
				case "verify":
					result, err = f.r.Execute(context.Background(), f.request("verify", nil))
				case "observe":
					result, err = f.r.Observe(context.Background())
				}
				if err != nil || result["safe_for_resume"] != false || result["runtime_terminal"] != "unknown" {
					t.Fatal(result, err)
				}
				for _, c := range f.calls {
					if c.Name == "docker" && len(c.Args) > 0 && c.Args[0] == "ps" {
						t.Fatal("read projection added runtime query")
					}
				}
				f.assertNoToggle()
			})
		}
	}
}

func TestCompleteRecoveryClearsOnlyOwnedProofAndLeavesTradingPaused(t *testing.T) {
	for _, kind := range []string{"safety", "runtime_unknown", "marker_only", "foreign", "active", "same_generation", "repair_pending", "empty_hold", "whitespace_hold", "empty_hold_active"} {
		t.Run(kind, func(t *testing.T) {
			f := newRecoveryFixture(t)
			if kind == "runtime_unknown" || kind == "marker_only" || kind == "same_generation" {
				f = runtimeGenerationFixture(t, "", kind == "same_generation", kind == "marker_only")
			} else {
				f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("go_paper_safety_in_progress\n"))
			}
			if kind == "foreign" {
				f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("human_pause\n"))
			}
			// Deployment.hold leaves an empty Gate; complete-recovery is its
			// Owner-approved removal once paused, flat and reconciled.
			if kind == "empty_hold" || kind == "empty_hold_active" {
				f.write("host/RECOVERY_REQUIRES_RECONCILIATION", nil)
			}
			if kind == "whitespace_hold" {
				f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte(" \n"))
			}
			if kind == "repair_pending" {
				f.write("host/portfolio-repair.pending.json", []byte("{}"))
			}
			f.active = kind == "active" || kind == "empty_hold_active"
			original := f.override
			watchdog := false
			f.override = func(c Command) (CommandResult, bool) {
				if c.Name == "systemctl" && strings.Join(c.Args, " ") == "start aiql-watchdog.timer" {
					watchdog = true
					return CommandResult{}, true
				}
				if original != nil {
					return original(c)
				}
				return CommandResult{}, false
			}
			result, err := f.r.CompleteRecovery(context.Background())
			allowed := kind == "safety" || kind == "runtime_unknown" || kind == "marker_only" || kind == "empty_hold" || kind == "whitespace_hold"
			if allowed {
				if err != nil || result["status"] != "recovery_completed_paused" || result["timers_enabled_active"] != false || result["transaction_authority"] != false || !watchdog || recoveryExists(f.r.gate) || recoveryExists(filepath.Join(f.r.host, "runtime-command.pending.json")) {
					t.Fatal(result, err, watchdog)
				}
			} else if err == nil || watchdog || !recoveryExists(f.r.gate) {
				t.Fatal("unsafe recovery completion", result, err, watchdog)
			}
			f.assertNoToggle()
			f.assertClean()
		})
	}
}
