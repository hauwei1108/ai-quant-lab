package papercontrol

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"
)

func TestDiagnosticSinkPreservesFiniteCauseAndCannotChangeFailure(t *testing.T) {
	for _, mode := range []string{"success", "failed", "timeout", "panic"} {
		t.Run(mode, func(t *testing.T) {
			f := newRecoveryFixture(t)
			f.brokerFailure = &Failure{Code: "broker_snapshot_failed", Details: map[string]any{"failure_stage": "orders_refresh", "failure_kind": "maintenance", "exception_type": "SystemMaintenance", "elapsed_ms": 5000, "provider_code": 503, "message": "PRIVATE_TRACE"}}
			calls := 0
			sink := DiagnosticSink(Config{StateDir: t.TempDir(), Runner: recoveryTestRunner(func(ctx context.Context, cmd Command) (CommandResult, error) {
				calls++
				if cmd.Name != "/usr/bin/python3" || strings.Join(cmd.Args, " ") != "-B /usr/local/bin/market_input_diagnostics.py record-control" {
					t.Fatal("sink reached unexpected capability")
				}
				deadline, ok := ctx.Deadline()
				if !ok || time.Until(deadline) > 400*time.Millisecond || cmd.Timeout > 400*time.Millisecond {
					t.Fatal("unbounded diagnostic child")
				}
				if strings.Contains(string(cmd.Input), "PRIVATE_") || !strings.Contains(string(cmd.Input), "SystemMaintenance") {
					t.Fatal("diagnostic cause lost or private", string(cmd.Input))
				}
				switch mode {
				case "failed":
					return CommandResult{ExitCode: 31}, nil
				case "timeout":
					return CommandResult{}, context.DeadlineExceeded
				case "panic":
					panic("sink failure")
				}
				return CommandResult{}, nil
			})})
			f.r.cfg.Emit = sink
			_, err := f.r.Inspect(context.Background())
			var failure *Failure
			if !errors.As(err, &failure) || failure.Code != "broker_snapshot_failed" || calls == 0 {
				t.Fatalf("sink changed original failure %v calls=%d", err, calls)
			}
			f.assertNoToggle()
		})
	}
}
