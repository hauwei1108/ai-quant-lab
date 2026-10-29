package papercontrol

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"
)

func TestNotificationMappingPreservesReadyAndSafeWithoutHidingToolCash(t *testing.T) {
	for _, tc := range []struct{ action, status, reason, component, notice string }{
		{"decide-premarket", "decision_accepted", "runtime", "premarket", "runtime"},
		{"trial-decide-intraday", "decision_ready", "fallback", "intraday", "fallback"},
		{"trial-decide-premarket", "decision_ready", "existing_decision", "premarket", "ready"},
		{"trial-eod-safety", "paused_after_single_trial_day", "", "eod", "safe"},
		{"trial-decide-premarket", "skipped", "trial_not_before", "", ""},
		{"decide-premarket", "skipped", "deadline", "", ""},
	} {
		component, notice := notificationForResult(tc.action, Outcome{Status: tc.status, Reason: tc.reason}, nil)
		if component != tc.component || notice != tc.notice {
			t.Fatalf("%+v got %s/%s", tc, component, notice)
		}
	}
	component, notice := notificationForResult("portfolio-tick", Outcome{Status: "tick_completed", Steps: []StepResult{{Status: "input_unavailable_cash"}}}, nil)
	if component != "session" || notice != "failed" {
		t.Fatal("tool failure was reported as normal cash")
	}
}

func TestNotificationRejectsUnregisteredContentBeforeExternalCalls(t *testing.T) {
	f := newDecisionFixture(t)
	for _, pair := range [][2]string{{"PRIVATE_BODY", "failed"}, {"session", "PRIVATE_BODY"}} {
		if _, err := f.c.Notify(context.Background(), pair[0], pair[1]); err == nil {
			t.Fatal("arbitrary outbound content accepted")
		}
	}
	if len(f.calls) != 0 {
		t.Fatal("invalid notification reached external adapter")
	}
	if files, _ := filepath.Glob(filepath.Join(f.c.cfg.StateDir, "alerts", "*.json")); len(files) != 0 {
		t.Fatal("invalid notification was recorded", files)
	}
}

// The local record is the delivery: the file and the journal line come first,
// and the Runtime receipt (which needs the Paper container) only keeps one
// trading day from recording the same alert twice. A receipt that cannot be
// read never suppresses the alert.
func TestNotificationIsRecordedLocallyAroundTheReceipt(t *testing.T) {
	for _, tc := range []struct {
		name        string
		receipt     string
		checkExit   int
		journalExit int
		markExit    int
		want        []string
		wantStatus  string
		wantReason  string
		wantErr     string
		wantFiles   int
	}{
		{"recorded", `{"delivered":false}`, 0, 0, 0, []string{"check", "journal", "mark"}, "recorded", "", "", 1},
		{"already_delivered", `{"delivered":true}`, 0, 0, 0, []string{"check"}, "already_delivered", "", "", 0},
		{"receipt_unavailable", ``, 7, 0, 0, []string{"check", "journal"}, "recorded_receipt_unavailable", "", "", 1},
		{"receipt_missing", `{}`, 0, 0, 0, []string{"check", "journal"}, "recorded_receipt_unavailable", "", "", 1},
		{"receipt_string", `{"delivered":"false"}`, 0, 0, 0, []string{"check", "journal"}, "recorded_receipt_unavailable", "", "", 1},
		{"receipt_null", `{"delivered":null}`, 0, 0, 0, []string{"check", "journal"}, "recorded_receipt_unavailable", "", "", 1},
		{"receipt_invalid_json", `{`, 0, 0, 0, []string{"check", "journal"}, "recorded_receipt_unavailable", "", "", 1},
		{"receipt_multiple", "{\"delivered\":false}\n{\"delivered\":false}", 0, 0, 0, []string{"check", "journal"}, "recorded_receipt_unavailable", "", "", 1},
		{"journal_unavailable", `{"delivered":false}`, 0, 31, 0, []string{"check", "journal", "mark"}, "recorded", "journal_unavailable", "", 1},
		{"mark_nonzero", `{"delivered":false}`, 0, 0, 9, []string{"check", "journal", "mark"}, "recorded", "", "portfolio_runtime_failed", 1},
	} {
		t.Run(tc.name, func(t *testing.T) {
			f := newDecisionFixture(t)
			calls := []string{}
			runner := recoveryTestRunner(func(ctx context.Context, cmd Command) (CommandResult, error) {
				if decisionCommand(cmd.Args, "paper-day") == "notification" {
					op := decisionArg(cmd.Args, "--notification-operation")
					calls = append(calls, op)
					if decisionArg(cmd.Args, "--notification-component") != "session" || decisionArg(cmd.Args, "--notification-status") != "failed" {
						t.Fatal("receipt identity drift")
					}
					if op == "check" {
						return CommandResult{ExitCode: tc.checkExit, Stdout: []byte(tc.receipt)}, nil
					}
					if op == "mark" {
						return CommandResult{ExitCode: tc.markExit, Stdout: []byte(`{"delivered":true}`)}, nil
					}
					t.Fatal("unregistered receipt operation", op)
				}
				if cmd.Name == "systemd-cat" {
					calls = append(calls, "journal")
					if strings.Join(cmd.Args, " ") != "-t aiql-alert -p err" || cmd.ExtraFiles == nil || len(cmd.ExtraFiles) != 0 {
						t.Fatal("unexpected journal operation", cmd.Args)
					}
					if strings.Contains(string(cmd.Input), "PRIVATE_") || !strings.Contains(string(cmd.Input), `"component":"session"`) {
						t.Fatal("private error escaped notification projection", string(cmd.Input))
					}
					return CommandResult{ExitCode: tc.journalExit}, nil
				}
				if cmd.Name == "aws" || cmd.Name == "systemd-run" {
					t.Fatal("outbound delivery attempted", cmd.Name)
				}
				// A failed read-only status must not suppress the finite failure
				// notification or expose the underlying private response.
				return CommandResult{ExitCode: 7, Stderr: []byte("PRIVATE_OBSERVATION")}, nil
			})
			f.c.cfg.Runner, f.c.recovery.cfg.Runner = runner, runner
			out, err := f.c.Notify(context.Background(), "session", "failed")
			if !reflect.DeepEqual(calls, tc.want) {
				t.Fatalf("calls %v, want %v", calls, tc.want)
			}
			if tc.wantErr == "" && err != nil {
				t.Fatal(err)
			}
			if tc.wantErr != "" && (err == nil || safeReason(err, "unknown") != tc.wantErr) {
				t.Fatalf("got %v, want %s", err, tc.wantErr)
			}
			if out.Status != tc.wantStatus || out.Reason != tc.wantReason || out.Action != "alert" || out.LiveEffect != "none" {
				t.Fatalf("outcome %+v", out)
			}
			files, _ := filepath.Glob(filepath.Join(f.c.cfg.StateDir, "alerts", "*.json"))
			if len(files) != tc.wantFiles {
				t.Fatalf("alert files %v", files)
			}
			if tc.wantFiles == 0 {
				return
			}
			raw, _ := os.ReadFile(files[0])
			var recorded map[string]any
			if json.Unmarshal(raw, &recorded) != nil || recorded["component"] != "session" || recorded["status"] != "failed" || recorded["observation_error"] == nil || recorded["transaction_authority"] != false || strings.Contains(string(raw), "PRIVATE_") {
				t.Fatal(string(raw))
			}
			if _, unavailable := recorded["receipt"]; unavailable != (tc.wantStatus == "recorded_receipt_unavailable") {
				t.Fatalf("receipt state %v", recorded["receipt"])
			}
			if !strings.Contains(filepath.Base(files[0]), "-session-failed-") {
				t.Fatal(files[0])
			}
		})
	}
}

func TestNotificationWithoutReceiptRecordsOneFilePerDayAndEveryOccurrenceInTheJournal(t *testing.T) {
	f := newDecisionFixture(t)
	journal := 0
	runner := recoveryTestRunner(func(ctx context.Context, cmd Command) (CommandResult, error) {
		if decisionCommand(cmd.Args, "paper-day") == "notification" {
			if decisionArg(cmd.Args, "--notification-operation") != "check" {
				t.Fatal("mark attempted without a receipt")
			}
			return CommandResult{ExitCode: 7}, nil
		}
		if cmd.Name == "systemd-cat" {
			journal++
			return CommandResult{}, nil
		}
		return CommandResult{ExitCode: 7}, nil
	})
	f.c.cfg.Runner, f.c.recovery.cfg.Runner = runner, runner
	for i, want := range []struct{ status, reason string }{{"recorded_receipt_unavailable", ""}, {"recorded_receipt_unavailable", "duplicate_pending"}, {"recorded_receipt_unavailable", "duplicate_pending"}} {
		out, err := f.c.Notify(context.Background(), "session", "failed")
		if err != nil || out.Status != want.status || out.Reason != want.reason {
			t.Fatalf("call %d: %+v %v", i, out, err)
		}
	}
	files, _ := filepath.Glob(filepath.Join(f.c.cfg.StateDir, "alerts", "*.json"))
	if len(files) != 1 || journal != 3 {
		t.Fatalf("files=%v journal=%d", files, journal)
	}
	// Another status of the same component is a different alert and gets its file.
	if out, err := f.c.Notify(context.Background(), "session", "ready"); err != nil || out.Reason != "" {
		t.Fatalf("%+v %v", out, err)
	}
	if files, _ := filepath.Glob(filepath.Join(f.c.cfg.StateDir, "alerts", "*.json")); len(files) != 2 {
		t.Fatalf("files=%v", files)
	}
	// A journal failure on the duplicate is reported as such, still without a second file.
	f.c.cfg.Runner, f.c.recovery.cfg.Runner = recoveryTestRunner(func(ctx context.Context, cmd Command) (CommandResult, error) {
		if cmd.Name == "systemd-cat" {
			return CommandResult{ExitCode: 1}, nil
		}
		return CommandResult{ExitCode: 7}, nil
	}), nil
	f.c.recovery.cfg.Runner = f.c.cfg.Runner
	if out, err := f.c.Notify(context.Background(), "session", "failed"); err != nil || out.Status != "recorded_receipt_unavailable" || out.Reason != "journal_unavailable" {
		t.Fatalf("%+v %v", out, err)
	}
	if files, _ := filepath.Glob(filepath.Join(f.c.cfg.StateDir, "alerts", "*.json")); len(files) != 2 {
		t.Fatalf("files=%v", files)
	}
}

func TestAsynchronousNotificationFailureDoesNotRewriteServiceResult(t *testing.T) {
	for _, transport := range []bool{false, true} {
		t.Run(map[bool]string{false: "nonzero", true: "transport"}[transport], func(t *testing.T) {
			f := newDecisionFixture(t)
			calls := 0
			f.c.cfg.Runner = recoveryTestRunner(func(ctx context.Context, cmd Command) (CommandResult, error) {
				calls++
				if cmd.Name != "systemd-run" || cmd.Timeout > 200*time.Millisecond {
					t.Fatal("notification dispatch may block trading")
				}
				if _, ok := ctx.Deadline(); !ok {
					t.Fatal("dispatch lacks bounded parent")
				}
				if transport {
					return CommandResult{}, errors.New("dispatcher unavailable")
				}
				return CommandResult{ExitCode: 31}, nil
			})
			value := Outcome{Status: "tick_completed"}
			f.c.NotifyCommandResult([]string{"portfolio-tick"}, value, errors.New("original worker failure"))
			out, err := f.c.FinishService(context.Background(), "portfolio-tick", strings.Repeat("a", 32))
			if err != nil || value.Status != "tick_completed" || out.Status != "collector_dispatched" || calls != 2 {
				t.Fatalf("dispatch rewrote service completion: %+v %v calls=%d", out, err, calls)
			}
		})
	}
}
