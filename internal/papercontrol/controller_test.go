package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

type advancingLock struct {
	base  *recoveryTestLocks
	after func()
}

func (l advancingLock) Lock(ctx context.Context, path string, d time.Duration) (Unlock, error) {
	u, e := l.base.Lock(ctx, path, d)
	if e == nil && l.after != nil {
		l.after()
	}
	return u, e
}

func TestTickRechecksEntryAfterLockAndNeverReplaysMissedOpen(t *testing.T) {
	f := newDecisionFixture(t)
	f.now = time.Date(2026, 10, 13, 8, 47, 59, 0, f.now.Location())
	f.c.cfg.Locks = advancingLock{f.locks, func() { f.now = f.now.Add(2 * time.Second) }}
	actions := []string{}
	f.c.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
		if a := decisionCommand(c.Args, "paper-portfolio"); a != "" {
			actions = append(actions, a)
			return recoveryTestObject(map[string]any{"status": "polled"}), nil
		}
		return f.run(ctx, c)
	})
	f.c.recovery.cfg.Runner = f.c.cfg.Runner
	out, err := f.c.Tick(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if strings.Join(actions, ",") != "poll-risk" || len(out.Steps) != 1 || out.Steps[0].Kind != "poll-risk" {
		t.Fatalf("missed entry replayed: %+v %v", out, actions)
	}
}

func TestTickDispatchesDecisionWithoutWaitingOrHoldingSafetyLock(t *testing.T) {
	f := newDecisionFixture(t)
	started := 0
	f.c.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
		if c.Name == "systemctl" {
			if strings.Join(c.Args, " ") != "start --no-block aiql-agent-paper-decision-premarket.service" {
				t.Fatal(c.Args)
			}
			for _, n := range f.locks.held {
				if n != 0 {
					t.Fatal("worker start held mutex")
				}
			}
			started++
			return CommandResult{}, nil
		}
		return f.run(ctx, c)
	})
	out, err := f.c.Tick(context.Background())
	if err != nil || started != 1 || len(f.models) != 0 || len(out.Steps) != 1 {
		t.Fatalf("%+v %v starts=%d", out, err, started)
	}
}

func TestSafetyFailureStillPausesWhenItsContextIsCancelled(t *testing.T) {
	f := newRecoveryFixture(t)
	f.active = true
	cfg := f.r.cfg
	base := cfg.Runner
	cfg.Runner = recoveryTestRunner(func(ctx context.Context, cmd Command) (CommandResult, error) {
		if ctx.Err() != nil {
			return CommandResult{}, ctx.Err()
		}
		return base.Run(ctx, cmd)
	})
	c, err := NewController(cfg)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	out, err := c.Safety(ctx)
	if err == nil || out.Status != "safety_pending" || !recoveryExists(c.recovery.gate) || f.active {
		t.Fatalf("cancelled safety left trading timers active: %+v %v active=%t", out, err, f.active)
	}
}

func TestSafetyReconcilesLostCloseResponseAndPreservesGate(t *testing.T) {
	f := newRecoveryFixture(t)
	c, err := NewController(f.r.cfg)
	if err != nil {
		t.Fatal(err)
	}
	actions := []string{}
	f.override = func(cmd Command) (CommandResult, bool) {
		switch a := decisionCommand(cmd.Args, "paper-portfolio"); a {
		case "exchange-date":
			return recoveryTestObject(map[string]any{"status": "resolved", "trading_date": "2026-10-02"}), true
		case "close-day":
			actions = append(actions, a)
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_TRACE")}, true
		case "reconcile":
			actions = append(actions, a)
			return recoveryTestObject(map[string]any{"status": "reconciled"}), true
		}
		return CommandResult{}, false
	}
	out, err := c.Safety(context.Background())
	if err == nil || out.Status != "safety_pending" || strings.Join(actions, ",") != "close-day,reconcile" || !recoveryExists(c.recovery.gate) || f.active {
		t.Fatalf("%+v %v actions=%v", out, err, actions)
	}
	for _, n := range f.locks.held {
		if n != 0 {
			t.Fatal("safety acquired unrelated mutex")
		}
	}
}

func TestControllerRejectsUnknownCommandsBeforeEffects(t *testing.T) {
	f := newDecisionFixture(t)
	for _, args := range [][]string{nil, {"shell", "echo bad"}, {"portfolio-tick", "extra"}, {"timeline", "../../db"}, {"migrate-daily", "bad\nvalue"}} {
		if _, err := f.c.Execute(context.Background(), args); err == nil {
			t.Fatal(args)
		}
	}
	if len(f.calls) != 0 {
		t.Fatal("invalid action reached side effect")
	}
}

func TestHostConfigurationNeverEvaluatesShellOrAcceptsDuplicates(t *testing.T) {
	base := "PROJECT_NAME='fixture'\nSECRETS_DIR='/etc/aiql/secrets'\n"
	path := filepath.Join(t.TempDir(), "host-control.conf")
	for _, suffix := range []string{"PROJECT_NAME='other'\n", "EXTRA='$(PRIVATE)'\n", "EXTRA='`PRIVATE`'\n", "EXTRA='" + strings.Repeat("x", 2049) + "'\n"} {
		_ = os.WriteFile(path, []byte(base+suffix), 0600)
		if _, err := ReadHostConfiguration(path); err == nil {
			t.Fatal("unsafe literal accepted")
		}
	}
	_ = os.WriteFile(path, []byte(base), 0600)
	value, err := ReadHostConfiguration(path)
	if err != nil || value["PROJECT_NAME"] != "fixture" || value["SECRETS_DIR"] != "/etc/aiql/secrets" {
		t.Fatal(value, err)
	}
	// Without the secrets directory the host cannot publish the Broker keys,
	// so the configuration is incomplete rather than silently cloud-less.
	_ = os.WriteFile(path, []byte("PROJECT_NAME='fixture'\n"), 0600)
	if _, err := ReadHostConfiguration(path); err == nil || PublicError(err, nil).Code != "host_configuration_missing" {
		t.Fatalf("missing SECRETS_DIR accepted: %v", err)
	}
}

func TestSafetyWithoutActiveProgramUsesExistingReductionAndKeepsPause(t *testing.T) {
	for _, known := range []bool{true, false} {
		t.Run(map[bool]string{true: "verified", false: "unknown"}[known], func(t *testing.T) {
			f := newRecoveryFixture(t)
			if err := os.Remove(f.r.contextPath); err != nil {
				t.Fatal(err)
			}
			f.active = true
			reduced := 0
			f.override = func(command Command) (CommandResult, bool) {
				if decisionCommand(command.Args, "paper-day") == "eod-safety" {
					reduced++
					if !strings.Contains(strings.Join(command.Args, " "), "--failure-triggered") {
						t.Fatal("missing close-only fallback")
					}
					return recoveryTestObject(map[string]any{"execution_cleanup_ready": known, "reconciled": known, "simulation": true, "live_effect": "none"}), true
				}
				return CommandResult{}, false
			}
			c, err := NewController(f.r.cfg)
			if err != nil {
				t.Fatal(err)
			}
			out, err := c.Safety(context.Background())
			if reduced != 1 || f.active || !recoveryExists(c.recovery.gate) || (err == nil) != known {
				t.Fatalf("%+v %v reduction=%d active=%t", out, err, reduced, f.active)
			}
			if known && out.Status != "safety_verified_paused" {
				t.Fatal(out)
			}
		})
	}
}
