package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// busyLocks fails a lock the test marks busy, as the file lock does when the
// trading tick or another control operation holds it.
type busyLocks struct {
	*recoveryTestLocks
	busy map[string]bool
}

func (l *busyLocks) Lock(ctx context.Context, path string, timeout time.Duration) (Unlock, error) {
	if l.busy[filepath.Base(path)] {
		return nil, fail("control_lock_busy")
	}
	return l.recoveryTestLocks.Lock(ctx, path, timeout)
}

func healHost(t *testing.T) (*hostFixture, *Controller, *busyLocks) {
	t.Helper()
	f := newHostFixture(t)
	locks := &busyLocks{recoveryTestLocks: f.locks, busy: map[string]bool{}}
	f.cfg.Locks = locks
	f.pointer("paper", f.image)
	f.containers["aiql-operational"] = "running"
	f.brokerActive, f.listening = true, true
	if err := os.WriteFile(filepath.Join(f.cfg.Root, "deployments", "paper.host-broker-required"), nil, 0o644); err != nil {
		t.Fatal(err)
	}
	c, err := NewController(f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	return f, c, locks
}

func TestHealRestartsTheBrokerThenTheContainerAndReleasesTheTickLockBeforeTheHealthWait(t *testing.T) {
	f, c, locks := healHost(t)
	lock := filepath.Join(f.cfg.StateDir, "portfolio-runtime.lock")
	heldAtDockerRestart, heldAtHealthWait := false, true
	base := f.cfg.Runner
	c.cfg.Runner = recoveryTestRunner(func(ctx context.Context, cmd Command) (CommandResult, error) {
		text := strings.Join(append([]string{cmd.Name}, cmd.Args...), " ")
		if text == "docker restart aiql-operational" {
			heldAtDockerRestart = locks.held[lock] > 0
		}
		if strings.Contains(text, "{{if .State.Health}}") && len(f.health) == 0 {
			heldAtHealthWait = heldAtHealthWait && locks.held[lock] > 0
		}
		return base.Run(ctx, cmd)
	})
	// The pre-check sees an unhealthy container; the health wait after the
	// restarts sees it healthy.
	f.health = []string{"running unhealthy"}
	result, err := c.Heal(context.Background())
	if err != nil || result["status"] != "healed" || result["transaction_authority"] != false {
		t.Fatalf("result=%v err=%v", result, err)
	}
	if !(f.index("systemctl restart aiql-host-broker.service") < f.index("docker restart aiql-operational")) || f.count("systemctl restart") != 1 || f.count("docker restart") != 1 {
		t.Fatalf("order: %v", f.calls)
	}
	if !heldAtDockerRestart || heldAtHealthWait || locks.held[lock] != 0 || locks.held[filepath.Join(f.cfg.StateDir, "control.lock")] != 0 {
		t.Fatalf("lock discipline: restart held=%v wait held=%v after=%d", heldAtDockerRestart, heldAtHealthWait, locks.held[lock])
	}
	// Through the command surface, with no arguments only.
	f.health = []string{"running unhealthy"}
	if value, err := c.Execute(context.Background(), []string{"heal"}); err != nil || value.(map[string]any)["status"] != "healed" {
		t.Fatalf("value=%v err=%v", value, err)
	}
	if _, err := c.Execute(context.Background(), []string{"heal", "paper"}); err == nil || PublicError(err, nil).Code != "control_arguments_invalid" {
		t.Fatalf("argument accepted: %v", err)
	}
}

func TestHealSkipsWhenThereIsNothingToRepairOrWhenItWouldCutATick(t *testing.T) {
	skipped := func(t *testing.T, f *hostFixture, c *Controller, reason string) {
		t.Helper()
		result, err := c.Heal(context.Background())
		if err != nil || result["status"] != "heal_skipped" || result["reason"] != reason {
			t.Fatalf("result=%v err=%v", result, err)
		}
		if f.count("systemctl restart") != 0 || f.count("docker restart") != 0 {
			t.Fatalf("%s: heal restarted something: %v", reason, f.calls)
		}
	}
	t.Run("paper_absent", func(t *testing.T) {
		f, c, _ := healHost(t)
		if err := os.Remove(filepath.Join(f.cfg.Root, "deployments", "paper.current")); err != nil {
			t.Fatal(err)
		}
		skipped(t, f, c, "paper_absent")
		if len(f.calls) != 0 {
			t.Fatalf("commands without a Paper: %v", f.calls)
		}
	})
	t.Run("container_not_on_current", func(t *testing.T) {
		f, c, _ := healHost(t)
		f.runningImage = f.other
		f.health = []string{"running unhealthy"}
		skipped(t, f, c, "container_not_on_current")
	})
	t.Run("already_healthy", func(t *testing.T) {
		f, c, _ := healHost(t)
		skipped(t, f, c, "already_healthy")
	})
	t.Run("healthy_container_but_broker_not_listening_is_repaired", func(t *testing.T) {
		f, c, _ := healHost(t)
		f.listening = false
		if result, err := c.Heal(context.Background()); err != nil || result["status"] != "healed" || f.count("systemctl restart aiql-host-broker.service") != 1 {
			t.Fatalf("result=%v err=%v calls=%v", result, err, f.calls)
		}
	})
	t.Run("tick_in_progress", func(t *testing.T) {
		f, c, locks := healHost(t)
		f.health = []string{"running unhealthy"}
		locks.busy["portfolio-runtime.lock"] = true
		skipped(t, f, c, "tick_in_progress")
	})
	t.Run("control_busy", func(t *testing.T) {
		f, c, locks := healHost(t)
		f.health = []string{"running unhealthy"}
		locks.busy["control.lock"] = true
		skipped(t, f, c, "control_busy")
		if f.count("docker") != 0 {
			t.Fatalf("inspected under another operation: %v", f.calls)
		}
	})
	t.Run("recovery_gate", func(t *testing.T) {
		f, c, _ := healHost(t)
		f.health = []string{"running unhealthy"}
		if err := os.MkdirAll(filepath.Dir(c.recovery.gate), 0o700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(c.recovery.gate, []byte("gate\n"), 0o600); err != nil {
			t.Fatal(err)
		}
		skipped(t, f, c, "recovery_gate")
		if f.count("docker") != 0 {
			t.Fatalf("inspected under a Gate: %v", f.calls)
		}
	})
	t.Run("recovery_gate_after_broker_restart", func(t *testing.T) {
		f, c, locks := healHost(t)
		f.health = []string{"running unhealthy"}
		f.restartHook = func(kind string) {
			if kind == "systemctl" {
				if err := os.MkdirAll(filepath.Dir(c.recovery.gate), 0o700); err != nil {
					t.Fatal(err)
				}
				if err := os.WriteFile(c.recovery.gate, []byte("gate\n"), 0o600); err != nil {
					t.Fatal(err)
				}
			}
		}
		result, err := c.Heal(context.Background())
		if err != nil || result["status"] != "heal_skipped" || result["reason"] != "recovery_gate_after_broker_restart" || f.count("systemctl restart") != 1 || f.count("docker restart") != 0 {
			t.Fatalf("result=%v err=%v calls=%v", result, err, f.calls)
		}
		if locks.held[filepath.Join(f.cfg.StateDir, "portfolio-runtime.lock")] != 0 {
			t.Fatal("tick lock left held")
		}
	})
}

func TestHealWithInvalidEvidenceOnlyRepairsAHostBrokerThatIsNotListening(t *testing.T) {
	record := func(f *hostFixture) {
		path := filepath.Join(f.cfg.Root, "paper", "runtime", "runtime.sqlite3.chain-invalid.json")
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte(`{"schema_version":1,"invalid":true}`+"\n"), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	for _, tc := range []struct {
		name              string
		active, listening bool
		deaf              bool
		broker            string
		brokerRestarts    int
	}{
		{"broker_listening", true, true, false, "listening", 0},
		{"broker_unit_down", false, false, false, "restarted", 1},
		{"broker_stale_socket", true, false, false, "restarted", 1},
		{"broker_never_listens", false, false, true, "not_listening", 1},
	} {
		t.Run(tc.name, func(t *testing.T) {
			f, c, locks := healHost(t)
			record(f)
			f.brokerActive, f.listening, f.deaf = tc.active, tc.listening, tc.deaf
			f.health = []string{"running unhealthy"}
			result, err := c.Heal(context.Background())
			if err != nil || result["status"] != "heal_skipped" || result["reason"] != "evidence_invalid" || result["broker"] != tc.broker {
				t.Fatalf("result=%v err=%v", result, err)
			}
			// The container keeps running for cancel, flatten, Snapshot and Reconcile.
			if f.count("systemctl restart aiql-host-broker.service") != tc.brokerRestarts || f.count("docker restart") != 0 {
				t.Fatalf("calls=%v", f.calls)
			}
			if locks.held[filepath.Join(f.cfg.StateDir, "portfolio-runtime.lock")] != 0 {
				t.Fatal("tick lock left held")
			}
		})
	}
	// An Owner-stop record heal cannot confirm keeps it away from Paper, but
	// not from the Broker repair that keeps the risk-reducing path reachable.
	t.Run("unconfirmed_owner_stop", func(t *testing.T) {
		f, c, _ := healHost(t)
		record(f)
		if err := os.MkdirAll(ownerStoppedPath(f.cfg), 0o700); err != nil {
			t.Fatal(err)
		}
		f.brokerActive, f.listening = false, false
		f.health = []string{"running unhealthy"}
		result, err := c.Heal(context.Background())
		if err != nil || result["reason"] != "evidence_invalid" || result["broker"] != "restarted" || f.count("docker restart") != 0 {
			t.Fatalf("result=%v err=%v calls=%v", result, err, f.calls)
		}
		// Once the evidence record is gone the unconfirmed stop still holds.
		if err := os.Remove(filepath.Join(f.cfg.Root, "paper", "runtime", "runtime.sqlite3.chain-invalid.json")); err != nil {
			t.Fatal(err)
		}
		if result, err := c.Heal(context.Background()); err != nil || result["reason"] != "paper_state_unknown" || f.count("docker restart") != 0 {
			t.Fatalf("result=%v err=%v", result, err)
		}
	})
	// A failed tick's safety close can create its Gate while heal probes the
	// Broker. That close does not repair the Broker itself, so heal's repair
	// beside invalid evidence goes ahead; Paper is still never restarted.
	t.Run("gate_appears_during_broker_probe", func(t *testing.T) {
		f, c, _ := healHost(t)
		record(f)
		if err := os.MkdirAll(filepath.Dir(c.recovery.gate), 0o700); err != nil {
			t.Fatal(err)
		}
		f.brokerActive, f.listening = false, false
		f.health = []string{"running unhealthy"}
		f.commandHook = func(text string) {
			if text == "systemctl is-active --quiet aiql-host-broker.service" {
				if err := os.WriteFile(c.recovery.gate, []byte("{}"), 0o600); err != nil {
					t.Fatal(err)
				}
			}
		}
		result, err := c.Heal(context.Background())
		if err != nil || result["reason"] != "evidence_invalid" || result["broker"] != "restarted" || f.count("systemctl restart aiql-host-broker.service") != 1 || f.count("docker restart") != 0 {
			t.Fatalf("result=%v err=%v calls=%v", result, err, f.calls)
		}
	})
	// The evidence record goes away while heal runs (the Owner repaired the
	// data): the unconfirmed stop still keeps heal from restarting anything.
	t.Run("evidence_removed_mid_heal", func(t *testing.T) {
		f, c, _ := healHost(t)
		record(f)
		if err := os.MkdirAll(ownerStoppedPath(f.cfg), 0o700); err != nil {
			t.Fatal(err)
		}
		f.listening = false
		f.health = []string{"running healthy"}
		evidence := filepath.Join(f.cfg.Root, "paper", "runtime", "runtime.sqlite3.chain-invalid.json")
		f.commandHook = func(text string) {
			if text == "systemctl is-active --quiet aiql-host-broker.service" {
				_ = os.Remove(evidence)
			}
		}
		result, err := c.Heal(context.Background())
		if err != nil || result["reason"] != "paper_state_unknown" || f.count("docker restart") != 0 || f.count("systemctl restart") != 0 || recoveryExists(evidence) {
			t.Fatalf("result=%v err=%v calls=%v", result, err, f.calls)
		}
	})
}
