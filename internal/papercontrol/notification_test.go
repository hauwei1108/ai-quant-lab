package papercontrol

import (
	"context"
	"errors"
	"reflect"
	"strings"
	"testing"
	"time"
)

func TestNotificationMappingPreservesReadyAndSafeWithoutHidingToolCash(t *testing.T) {
	for _, tc := range []struct{ action, status, reason, component, notice string }{
		{"decide-premarket", "decision_accepted", "codex", "premarket", "codex"},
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
}

func TestNotificationDeliveryReceiptOrdering(t *testing.T) {
	for _, tc := range []struct {
		name        string
		receipt     string
		publishExit int
		publishErr  error
		markExit    int
		want        []string
		wantErr     string
	}{
		{"delivered", `{"delivered":false}`, 0, nil, 0, []string{"check", "publish", "mark"}, ""},
		{"already_delivered", `{"delivered":true}`, 0, nil, 0, []string{"check"}, ""},
		{"publish_nonzero", `{"delivered":false}`, 31, nil, 0, []string{"check", "publish"}, "notification_delivery_failed"},
		{"publish_transport", `{"delivered":false}`, 0, errors.New("PRIVATE_TRANSPORT"), 0, []string{"check", "publish"}, "notification_delivery_failed"},
		{"receipt_missing", `{}`, 0, nil, 0, []string{"check"}, "notification_receipt_invalid"},
		{"receipt_string", `{"delivered":"false"}`, 0, nil, 0, []string{"check"}, "notification_receipt_invalid"},
		{"receipt_null", `{"delivered":null}`, 0, nil, 0, []string{"check"}, "notification_receipt_invalid"},
		{"receipt_invalid_json", `{`, 0, nil, 0, []string{"check"}, "notification_receipt_invalid"},
		{"receipt_multiple", "{\"delivered\":false}\n{\"delivered\":false}", 0, nil, 0, []string{"check"}, "notification_receipt_invalid"},
		{"mark_nonzero", `{"delivered":false}`, 0, nil, 9, []string{"check", "publish", "mark"}, "portfolio_runtime_failed"},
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
						return CommandResult{Stdout: []byte(tc.receipt)}, nil
					}
					if op == "mark" {
						return CommandResult{ExitCode: tc.markExit, Stdout: []byte(`{"delivered":true}`)}, nil
					}
					t.Fatal("unregistered receipt operation", op)
				}
				if cmd.Name == "aws" {
					calls = append(calls, "publish")
					if len(cmd.Args) < 2 || cmd.Args[0] != "sns" || cmd.Args[1] != "publish" {
						t.Fatal("unexpected outbound operation")
					}
					if strings.Contains(strings.Join(cmd.Args, " "), "PRIVATE_") {
						t.Fatal("private error escaped notification projection")
					}
					return CommandResult{ExitCode: tc.publishExit}, tc.publishErr
				}
				// A failed read-only status must not suppress the finite failure
				// notification or expose the underlying private response.
				return CommandResult{ExitCode: 7, Stderr: []byte("PRIVATE_OBSERVATION")}, nil
			})
			f.c.cfg.Runner, f.c.recovery.cfg.Runner = runner, runner
			_, err := f.c.Notify(context.Background(), "session", "failed")
			if !reflect.DeepEqual(calls, tc.want) {
				t.Fatalf("calls %v, want %v", calls, tc.want)
			}
			if tc.wantErr == "" && err != nil {
				t.Fatal(err)
			}
			if tc.wantErr != "" && (err == nil || safeReason(err, "unknown") != tc.wantErr) {
				t.Fatalf("got %v, want %s", err, tc.wantErr)
			}
		})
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
