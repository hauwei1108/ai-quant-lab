package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// These preserve the safety failures previously exercised through extracted
// Bash. Neither a failed Gate write nor a failed disable may become success.
func TestSafetyGateWriteDisableAndSymlinkFailuresRemainVisible(t *testing.T) {
	for _, scenario := range []string{"gate_write", "disable", "gate_symlink"} {
		t.Run(scenario, func(t *testing.T) {
			f := newRecoveryFixture(t)
			f.active = true
			cfg := f.r.cfg
			if scenario == "gate_write" {
				cfg.StateDir = filepath.Join(cfg.Root, "blocked-host")
				if err := os.WriteFile(cfg.StateDir, []byte("immutable blocker"), 0600); err != nil {
					t.Fatal(err)
				}
			}
			c, err := NewController(cfg)
			if err != nil {
				t.Fatal(err)
			}
			target := filepath.Join(cfg.Root, "foreign-target")
			if scenario == "gate_symlink" {
				if err = os.MkdirAll(cfg.StateDir, 0700); err != nil {
					t.Fatal(err)
				}
				if err = os.Symlink(target, c.recovery.gate); err != nil {
					t.Skipf("symlink requires local privilege: %v", err)
				}
			}
			var operations []string
			f.override = func(command Command) (CommandResult, bool) {
				if command.Name == "systemctl" && len(command.Args) > 0 && command.Args[0] == "disable" && scenario == "disable" {
					return CommandResult{ExitCode: 1}, true
				}
				switch action := decisionCommand(command.Args, "paper-portfolio"); action {
				case "exchange-date":
					return recoveryTestObject(map[string]any{"trading_date": "2026-10-01"}), true
				case "close-day":
					operations = append(operations, action)
					if scenario == "disable" {
						return CommandResult{ExitCode: 1}, true
					}
					return recoveryTestObject(map[string]any{"status": "closed"}), true
				case "reconcile":
					operations = append(operations, action)
					return recoveryTestObject(map[string]any{"day_lane_flat": true, "pending_order": false, "simulation": true, "live_effect": "none"}), true
				}
				return CommandResult{}, false
			}
			out, err := c.Safety(context.Background())
			if err == nil || out.Status != "safety_pending" || strings.Join(operations, ",") != "close-day,reconcile" {
				t.Fatalf("unsafe terminal %+v %v calls=%v", out, err, operations)
			}
			disables := 0
			for _, call := range f.calls {
				if call.Name == "systemctl" && len(call.Args) > 0 {
					if call.Args[0] == "enable" {
						t.Fatal("Safety enabled trading")
					}
					if call.Args[0] == "disable" {
						disables++
					}
				}
			}
			if disables != 1 {
				t.Fatal("failure did not attempt bounded timer disable", disables)
			}
			if f.active != (scenario == "disable") {
				t.Fatal("timer state did not reflect actual disable result")
			}
			if scenario == "gate_symlink" {
				info, e := os.Lstat(c.recovery.gate)
				if e != nil || info.Mode()&os.ModeSymlink == 0 {
					t.Fatal("foreign Gate replaced")
				}
				if _, e = os.Stat(target); !os.IsNotExist(e) {
					t.Fatal("Gate symlink target followed")
				}
			}
			if scenario == "gate_write" {
				raw, e := os.ReadFile(cfg.StateDir)
				if e != nil || string(raw) != "immutable blocker" {
					t.Fatal("foreign parent was changed")
				}
			}
			if scenario == "disable" && !recoveryExists(c.recovery.gate) {
				t.Fatal("failed disable lost safety Gate")
			}
		})
	}
}

func TestTickRetainsLateCloseAndPostPollCatchup(t *testing.T) {
	for _, tc := range []struct{ name, start, after, failed, want string }{
		{"late_finalize", "13:46", "", "", "close-session"},
		{"poll_cross_backup", "13:42", "13:44", "", "poll-risk,close-opening-weakness,close-day"},
		{"poll_cross_finalize", "13:42", "13:46", "", "poll-risk,close-opening-weakness,close-session"},
		{"close_cross_finalize", "13:43", "13:46", "", "close-day,close-session"},
		{"failed_poll", "13:42", "13:46", "poll-risk", "poll-risk"},
		{"failed_close", "13:43", "13:46", "close-day", "close-day"},
		{"failed_finalize", "13:46", "", "close-session", "close-session"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			f := newDecisionFixture(t)
			at := func(clock string) time.Time {
				v, e := time.ParseInLocation("2006-01-02 15:04", "2026-10-13 "+clock, f.now.Location())
				if e != nil {
					t.Fatal(e)
				}
				return v
			}
			f.now = at(tc.start)
			var actions []string
			runner := recoveryTestRunner(func(ctx context.Context, command Command) (CommandResult, error) {
				if action := decisionCommand(command.Args, "paper-portfolio"); action != "" {
					actions = append(actions, action)
					if len(actions) == 1 && tc.after != "" {
						f.now = at(tc.after)
					}
					if action == tc.failed {
						return CommandResult{ExitCode: 1}, nil
					}
					// D1's own exit (13:40-13:42) answers for its strategy.
					return recoveryTestObject(map[string]any{"status": "closed", "strategy_id": openingWeaknessStrategyID, "simulation": true, "live_effect": "none"}), nil
				}
				return f.run(ctx, command)
			})
			f.c.cfg.Runner, f.c.recovery.cfg.Runner = runner, runner
			out, err := f.c.Tick(context.Background())
			if (err != nil) != (tc.failed != "") || strings.Join(actions, ",") != tc.want {
				t.Fatalf("catch-up lost: actions=%v want=%s out=%+v err=%v", actions, tc.want, out, err)
			}
		})
	}
}

func TestNightTickFinishesAfterSlowRiskPollWithinExistingCloseWindow(t *testing.T) {
	for _, start := range []string{"04:49", "04:56", "04:59"} {
		t.Run(start, func(t *testing.T) {
			f := newDecisionFixture(t)
			at := func(clock string) time.Time {
				v, err := time.ParseInLocation("2006-01-02 15:04", "2026-10-14 "+clock, f.now.Location())
				if err != nil {
					t.Fatal(err)
				}
				return v
			}
			f.now = at(start)
			var actions []string
			runner := recoveryTestRunner(func(ctx context.Context, cmd Command) (CommandResult, error) {
				if action := decisionCommand(cmd.Args, "paper-portfolio"); action != "" {
					actions = append(actions, action)
					if action == "poll-risk" {
						f.now = at("04:56")
					}
					return recoveryTestObject(map[string]any{"status": "session_closed", "day_lane_flat": true, "pending_order": false, "simulation": true, "live_effect": "none"}), nil
				}
				return f.run(ctx, cmd)
			})
			f.c.cfg.Runner, f.c.recovery.cfg.Runner = runner, runner
			_, err := f.c.Tick(context.Background())
			want := "close-session,observe-night-session"
			if start == "04:49" {
				want = "poll-risk," + want
			}
			if err != nil || strings.Join(actions, ",") != want {
				t.Fatalf("slow night work missed finalization: %v %v", actions, err)
			}
		})
	}
}
