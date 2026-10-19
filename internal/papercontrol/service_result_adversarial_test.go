package papercontrol

import (
	"context"
	"fmt"
	"strings"
	"testing"
)

func TestCollectServiceRejectsContradictoryFailedUnit(t *testing.T) {
	f := newRecoveryFixture(t)
	c, e := NewController(f.r.cfg)
	if e != nil {
		t.Fatal(e)
	}
	invocation := strings.Repeat("a", 32)
	captured := ""
	c.cfg.Runner = recoveryTestRunner(func(_ context.Context, cmd Command) (CommandResult, error) {
		if cmd.Name == "systemctl" {
			return CommandResult{Stdout: []byte(fmt.Sprintf("Id=aiql-portfolio-paper-tick.service\nLoadState=loaded\nUnitFileState=static\nActiveState=failed\nJob=0\nInvocationID=%s\nResult=success\nExecMainStatus=0\n", invocation))}, nil
		}
		if cmd.Name == "/usr/local/bin/aiql-agent-paper-log-uploader" {
			captured = cmd.Args[len(cmd.Args)-1]
			return CommandResult{}, nil
		}
		if cmd.Name == "systemd-run" {
			return CommandResult{}, nil
		}
		t.Fatalf("unexpected command %s", cmd.Name)
		return CommandResult{}, nil
	})
	c.recovery.cfg.Runner = c.cfg.Runner
	value, e := c.CollectService(context.Background(), "portfolio-tick", invocation)
	if e == nil {
		row, ok := value.(map[string]any)
		if !ok || row["service_success"] == true || captured == "0" {
			t.Fatalf("contradictory failed unit reported successful: capture=%q response=%v", captured, value)
		}
	} else if captured == "0" {
		t.Fatal("error still emitted success capture")
	}
}

func TestFinishServiceUsesOnlyOrderingReference(t *testing.T) {
	f := newDecisionFixture(t)
	invocation := f.c.cfg.Configuration["INVOCATION_ID"]
	calls := 0
	f.c.cfg.Runner = recoveryTestRunner(func(_ context.Context, cmd Command) (CommandResult, error) {
		calls++
		if cmd.Name != "systemd-run" {
			t.Fatalf("source activation attempted: %s", cmd.Name)
		}
		after, noBlock := false, false
		for _, arg := range cmd.Args {
			if arg == "After=aiql-portfolio-paper-tick.service" {
				after = true
			}
			if arg == "--no-block" {
				noBlock = true
			}
			if strings.Contains(arg, "Requires=") || strings.Contains(arg, "Wants=") || arg == "enable" || arg == "start" {
				t.Fatalf("collector can activate source: %q", arg)
			}
		}
		if !after || !noBlock {
			t.Fatal("missing ordering-only asynchronous reference")
		}
		return CommandResult{}, nil
	})
	if _, e := f.c.FinishService(context.Background(), "portfolio-tick", invocation); e != nil || calls != 1 {
		t.Fatal(e, calls)
	}
}

func TestCollectServiceRejectsReplacementInvocation(t *testing.T) {
	f := newRecoveryFixture(t)
	c, e := NewController(f.r.cfg)
	if e != nil {
		t.Fatal(e)
	}
	invocation := strings.Repeat("a", 32)
	calls := 0
	c.cfg.Runner = recoveryTestRunner(func(_ context.Context, cmd Command) (CommandResult, error) {
		if cmd.Name != "systemctl" {
			calls++
			return CommandResult{}, nil
		}
		return CommandResult{Stdout: []byte(fmt.Sprintf("Id=aiql-portfolio-paper-tick.service\nLoadState=loaded\nUnitFileState=static\nActiveState=inactive\nJob=0\nInvocationID=%s\nResult=success\nExecMainStatus=0\n", strings.Repeat("b", 32)))}, nil
	})
	c.recovery.cfg.Runner = c.cfg.Runner
	_, e = c.CollectService(context.Background(), "portfolio-tick", invocation)
	if safeReason(e, "") != "service_invocation_changed" || calls != 0 {
		t.Fatal("replacement invocation captured or activated", e, calls)
	}
}
