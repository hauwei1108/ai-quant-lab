package papercontrol

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"
)

func TestRecoveryRetirementFiniteCauseProjection(t *testing.T) {
	valid := recoveryObject{"failure_stage": "orders_refresh", "failure_kind": "maintenance", "exception_type": "SystemMaintenance", "elapsed_ms": 5000, "provider_code": 503}
	cases := []struct {
		name    string
		details recoveryObject
		want    recoveryObject
	}{
		{"finite", valid, valid},
		{"private", recoveryObject{"message": "PRIVATE_SECRET", "raw_account": "PRIVATE_SECRET", "nested": recoveryObject{"failure_kind": "timeout"}}, recoveryObject{}},
		{"types", recoveryObject{"failure_stage": []any{}, "failure_kind": recoveryObject{}, "exception_type": true, "elapsed_ms": true, "provider_code": true}, recoveryObject{}},
		{"range", recoveryObject{"failure_stage": "PRIVATE_SECRET", "failure_kind": "PRIVATE_SECRET", "exception_type": "PRIVATE_SECRET", "elapsed_ms": 150001, "provider_code": 999}, recoveryObject{}},
		{"negative", recoveryObject{"elapsed_ms": -1, "provider_code": 200}, recoveryObject{}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			f := newRecoveryFixture(t)
			f.brokerFailure = &Failure{Code: "broker_service_error", Details: tc.details}
			value, err := f.r.Inspect(context.Background())
			recoveryWantCode(t, err, "broker_service_error")
			out := PublicError(err, value)
			// Compare the actual public failure representation, including JSON
			// number normalization, instead of a duplicate sanitizer.
			if string(recoveryCanonical(out.Details)) != string(recoveryCanonical(tc.want)) {
				t.Fatalf("public cause=%v want=%v", out.Details, tc.want)
			}
			if strings.Contains(string(recoveryCanonical(out)), "PRIVATE") || strings.Contains(string(recoveryCanonical(f.events)), "PRIVATE") {
				t.Fatal("private Broker fields escaped")
			}
			snapshots := 0
			for _, c := range f.calls {
				if recoveryHas(c.Args, "simulation-snapshot") {
					snapshots++
				}
			}
			if snapshots != 1 || len(f.events) != 1 {
				t.Fatal("read retried or diagnostic missing", snapshots, f.events)
			}
			f.assertNoToggle()
			f.assertClean()
		})
	}
}

func TestRecoveryRetirementVerifyAndCashUnsafeMatrix(t *testing.T) {
	for _, mode := range []string{"verify", "cash"} {
		for _, kind := range []string{"position", "active_order", "unknown_order", "pending", "day_held", "multi_held", "reconcile", "snapshot", "live", "service", "trial", "trial_queued"} {
			t.Run(mode+"/"+kind, func(t *testing.T) {
				f := newRecoveryFixture(t)
				switch kind {
				case "position":
					f.positions = 1
				case "active_order":
					f.activeOrders = 1
				case "unknown_order":
					f.unknown = 1
				case "pending":
					f.pending = true
				case "day_held":
					f.dayHeld = true
				case "multi_held":
					f.multiHeld = true
				case "reconcile":
					f.reconcileFail = true
				case "snapshot":
					f.brokerFailure = &Failure{Code: "broker_timeout"}
				case "service":
					f.changeSnapshot = true
				case "trial":
					f.trial = true
				case "trial_queued":
					f.trialQueued = true
				case "live":
					f.override = func(c Command) (CommandResult, bool) {
						if c.Name == "docker" && recoveryHas(c.Args, "aiql-live") {
							return CommandResult{Stdout: []byte("running")}, true
						}
						return CommandResult{}, false
					}
				}
				var err error
				if mode == "verify" {
					f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte{})
					before, _ := f.r.gateObservation()
					_, err = f.r.Execute(context.Background(), f.request("verify", nil))
					after, _ := f.r.gateObservation()
					if !recoveryGateEqual(before, after) {
						t.Fatal("verification changed a foreign Gate")
					}
				} else {
					f.active = true
					unlock, _ := f.locks.Lock(context.Background(), filepath.Join(f.r.host, "portfolio-runtime.lock"), 0)
					defer unlock()
					_, err = f.r.InputCash(context.Background(), "2026-10-02")
				}
				if err == nil {
					t.Fatal("unsafe observation accepted")
				}
				f.assertNoToggle()
				f.assertClean()
			})
		}
	}
}

func TestRecoveryRetirementInspectPreservesContextValidityAndExactPositionFacts(t *testing.T) {
	f := newRecoveryFixture(t)
	f.positions = 1
	f.rows = []any{recoveryObject{"code": "TMFJ6", "direction": "Sell", "quantity": 1, "price": 49066, "last_price": 49070, "pnl": -40, "account_id": "PRIVATE_SECRET"}}
	got, err := f.r.Inspect(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	want := []any{recoveryObject{"code": "TMFJ6", "direction": "Sell", "quantity": 1, "price": 49066, "last_price": 49070, "pnl": -40}}
	if string(recoveryCanonical(got["position_observation"])) != string(recoveryCanonical(want)) {
		t.Fatal(got["position_observation"])
	}
	if got["context_not_before"] != f.now.Add(-24*time.Hour).Format(time.RFC3339) || got["context_expires_at"] != f.now.Add(24*time.Hour).Format(time.RFC3339) {
		t.Fatal("Context validity omitted", got)
	}
	f.assertNoToggle()
	for _, c := range f.calls {
		if recoveryHas(c.Args, "reconcile") || recoveryHas(c.Args, "execution-submit") || recoveryHas(c.Args, "execution-cancel") {
			t.Fatal("inspect mutated Broker", c.Args)
		}
	}
}

func TestRecoveryRetirementMalformedBrokerCodeRemainsGeneric(t *testing.T) {
	for _, code := range []any{"PRIVATE_SECRET", nil, []any{}} {
		f := newRecoveryFixture(t)
		f.override = func(c Command) (CommandResult, bool) {
			if recoveryHas(c.Args, "simulation-snapshot") {
				return CommandResult{ExitCode: 6, Stdout: recoveryCanonical(recoveryObject{"status": "error", "error": recoveryObject{"code": code, "message": "PRIVATE_SECRET"}}), Stderr: []byte("PRIVATE_SECRET")}, true
			}
			return CommandResult{}, false
		}
		_, err := f.r.Inspect(context.Background())
		recoveryWantCode(t, err, "broker_snapshot_failed")
		if strings.Contains(string(recoveryCanonical(PublicError(err, nil))), "PRIVATE") || strings.Contains(string(recoveryCanonical(f.events)), "PRIVATE") {
			t.Fatal("unregistered cause escaped")
		}
		f.assertNoToggle()
		f.assertClean()
	}
}

func TestRecoveryRetirementPositionProjectionRejectsEveryMalformedNumericField(t *testing.T) {
	for _, value := range []any{json.Number("1e309"), json.Number("-1e309"), json.Number("10000000000000"), true, recoveryObject{}, []any{}} {
		got := recoveryPositionObservation([]any{map[string]any{"code": "PRIVATE_ACCOUNT", "direction": "PRIVATE_SECRET", "quantity": value, "price": value, "last_price": value, "pnl": value}})
		want := []any{recoveryObject{"code": nil, "direction": nil, "quantity": nil, "price": nil, "last_price": nil, "pnl": nil}}
		if string(recoveryCanonical(got)) != string(recoveryCanonical(want)) {
			t.Fatal("malformed position projected", got)
		}
	}
	for _, rows := range []any{nil, recoveryObject{}, []any{nil}, []any{recoveryObject{}, recoveryObject{}, recoveryObject{}}} {
		if recoveryPositionObservation(rows) != nil {
			t.Fatal("malformed position rows accepted")
		}
	}
}

func TestRecoveryGateCrashHelper(t *testing.T) {
	root := os.Getenv("AIQL_RECOVERY_CRASH_TEST_ROOT")
	if root == "" {
		return
	}
	r, err := NewRecovery(Config{Root: root, StateDir: filepath.Join(root, "host"), Runner: recoveryTestRunner(func(context.Context, Command) (CommandResult, error) {
		return CommandResult{}, fail("unexpected_external_command")
	}), Locks: &recoveryTestLocks{held: map[string]int{}}, ShareFile: func(string) error { return nil }})
	if err != nil {
		t.Fatal(err)
	}
	binding := recoveryObject{"release_id": "fixture-release", "context_sha256": strings.Repeat("a", 64), "program_sha256": strings.Repeat("b", 64), "image_digest": recoveryTestImage}
	if err = r.createGate(binding); err != nil {
		t.Fatal(err)
	}
	fmt.Println("gate-created")
	time.Sleep(10 * time.Second)
	t.Fatal("parent did not terminate the isolated process")
}

func TestRecoveryProcessKillPreservesDurableGate(t *testing.T) {
	root := t.TempDir()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, os.Args[0], "-test.run=^TestRecoveryGateCrashHelper$")
	cmd.Env = append(os.Environ(), "AIQL_RECOVERY_CRASH_TEST_ROOT="+root)
	pipe, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err = cmd.Start(); err != nil {
		t.Fatal(err)
	}
	defer func() { _ = cmd.Process.Kill(); _ = cmd.Wait(); _ = pipe.Close() }()
	line, err := bufio.NewReader(pipe).ReadString('\n')
	if err != nil || line != "gate-created\n" {
		t.Fatalf("Gate publication not observed: %q %v", line, err)
	}
	if err = cmd.Process.Kill(); err != nil {
		t.Fatal(err)
	}
	_ = cmd.Wait()
	path := filepath.Join(root, "host/RECOVERY_REQUIRES_RECONCILIATION")
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var got recoveryObject
	if json.Unmarshal(raw, &got) != nil || got["purpose"] != "portfolio_resume_intent" {
		t.Fatal("kill removed or corrupted Gate")
	}
	before := append([]byte(nil), raw...)
	r, err := NewRecovery(Config{Root: root, StateDir: filepath.Join(root, "host"), Runner: recoveryTestRunner(func(context.Context, Command) (CommandResult, error) {
		return CommandResult{}, fail("unexpected_external_command")
	}), Locks: &recoveryTestLocks{held: map[string]int{}}, ShareFile: func(string) error { return nil }})
	if err != nil {
		t.Fatal(err)
	}
	stamp, err := r.gateObservation()
	if err != nil || stamp == nil {
		t.Fatal("restarted observer lost Gate", err)
	}
	after, _ := os.ReadFile(path)
	if !reflect.DeepEqual(before, after) {
		t.Fatal("observation changed durable Gate")
	}
}
