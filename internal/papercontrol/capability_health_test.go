package papercontrol

import (
	"context"
	"encoding/json"
	"os"
	"strings"
	"testing"
)

func TestValidationSnapshotIsIndependentOfTradingContextAndBounded(t *testing.T) {
	for _, missing := range []bool{false, true} {
		t.Run(map[bool]string{false: "invalid", true: "missing"}[missing], func(t *testing.T) {
			f := newRecoveryFixture(t)
			if missing {
				if err := os.Remove(f.r.contextPath); err != nil {
					t.Fatal(err)
				}
			} else {
				f.write("paper/runtime/agent-paper-runtime-context.json", []byte(`{"invalid":true}`))
			}
			c, err := NewController(f.r.cfg)
			if err != nil {
				t.Fatal(err)
			}
			v, err := c.Execute(context.Background(), []string{"validation-snapshot"})
			if err != nil {
				t.Fatal(err)
			}
			raw, _ := json.Marshal(v)
			var got map[string]any
			_ = json.Unmarshal(raw, &got)
			if got["status"] != "passed" || got["scope"] != "real_read_only_snapshot" || got["orders_verified"] != true || got["transaction_authority"] != false {
				t.Fatalf("invalid projection %s", raw)
			}
			for _, key := range []string{"current_total_contracts", "active_order_count", "unknown_order_count"} {
				if got[key] != float64(0) {
					t.Fatal(key, got[key])
				}
			}
			for _, forbidden := range []string{"position_observation", "safe_for_resume", "account", "PRIVATE_"} {
				if strings.Contains(string(raw), forbidden) {
					t.Fatal("unbounded snapshot projection", string(raw))
				}
			}
		})
	}
}

func TestValidationSnapshotRejectsActivityUnknownOrdersAndChangedHealth(t *testing.T) {
	for _, name := range []string{"active_timer", "malformed_pending", "unverified_orders", "stale_snapshot", "live_running"} {
		t.Run(name, func(t *testing.T) {
			f := newRecoveryFixture(t)
			switch name {
			case "active_timer":
				f.active = true
			case "malformed_pending":
				f.write("host/runtime-command.pending.json", []byte(`{"invalid":true}`))
			case "unverified_orders":
				f.snapshotMutate = func(data, snapshot recoveryObject) {
					data["orders_verified"] = false
					snapshot["orders_verified"] = false
				}
			case "stale_snapshot":
				f.snapshotMutate = func(data, snapshot recoveryObject) {
					data["as_of"] = "2020-01-01T00:00:00Z"
					snapshot["as_of"] = data["as_of"]
				}
			case "live_running":
				f.override = func(cmd Command) (CommandResult, bool) {
					if cmd.Name == "docker" && cmd.Args[len(cmd.Args)-1] == "aiql-live" {
						return CommandResult{Stdout: []byte("running")}, true
					}
					return CommandResult{}, false
				}
			}
			c, err := NewController(f.r.cfg)
			if err != nil {
				t.Fatal(err)
			}
			if _, err = c.Execute(context.Background(), []string{"validation-snapshot"}); err == nil {
				t.Fatal("unsafe validation passed")
			}
		})
	}
}

func TestSafetyBrokerSetupCannotRunWithoutGate(t *testing.T) {
	f := newRecoveryFixture(t)
	c, err := NewController(f.r.cfg)
	if err != nil {
		t.Fatal(err)
	}
	if err = c.ensureSafetyBroker(context.Background()); err == nil {
		t.Fatal("safety setup without admission gate")
	}
	if len(f.calls) != 0 {
		t.Fatal("setup reached runtime before Gate")
	}
}

func TestUnsafeGateUsesRecoveryContractAndPreservesForeignBytes(t *testing.T) {
	f := newRecoveryFixture(t)
	c, err := NewController(f.r.cfg)
	if err != nil {
		t.Fatal(err)
	}
	if err = c.markUnsafe(); err != nil {
		t.Fatal(err)
	}
	intent, err := c.recovery.resumeIntent(context.Background(), recoveryObject{})
	if err != nil || intent["purpose"] != "portfolio_runtime_unknown_recovery" {
		t.Fatal("new Go Gate has no recovery reader", intent, err)
	}
	if !recoveryExists(c.recovery.gate) {
		t.Fatal("parsing Gate cleared it without safety proof")
	}
	foreign := []byte("foreign_safety_gate\n")
	if err = os.WriteFile(c.recovery.gate, foreign, 0600); err != nil {
		t.Fatal(err)
	}
	if err = c.markUnsafe(); err != nil {
		t.Fatal(err)
	}
	after, _ := os.ReadFile(c.recovery.gate)
	if string(after) != string(foreign) {
		t.Fatal("foreign gate overwritten")
	}
	if _, err = c.recovery.resumeIntent(context.Background(), recoveryObject{}); err == nil {
		t.Fatal("foreign gate adopted")
	}
}
