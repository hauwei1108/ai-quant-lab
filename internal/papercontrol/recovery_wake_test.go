package papercontrol

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

type recoveryWakeFixture struct {
	f                               *recoveryFixture
	started                         bool
	state, result, exit, invocation string
	reads, unitReads                int
	receiptChange                   func(recoveryObject)
	afterReceipt                    func()
	afterEnable                     func()
	terminalAfter                   int
}

func newRecoveryWakeFixture(t *testing.T) *recoveryWakeFixture {
	f := newRecoveryFixture(t)
	w := &recoveryWakeFixture{f: f, state: "inactive", result: "success", exit: "0", invocation: strings.Repeat("e", 32)}
	f.before = func(c Command) {
		if c.Name == "systemctl" && c.Args[0] == "enable" && c.Args[len(c.Args)-1] == "aiql-portfolio-paper-tick.timer" {
			if f.locks.Owned(filepath.Join(f.r.host, "agent-paper-safety.lock")) {
				t.Fatal("timer enable holds safety mutex")
			}
			if !f.r.gateMatches(f.r.ownedGate) {
				t.Fatal("enable missing owned gate")
			}
			w.started = true
			if w.afterEnable != nil {
				w.afterEnable()
			}
		}
	}
	f.override = w.run
	return w
}
func (w *recoveryWakeFixture) run(c Command) (CommandResult, bool) {
	f := w.f
	text := strings.Join(c.Args, " ")
	if c.Name == "systemctl" && c.Args[0] == "show" {
		blocks := []string{}
		if w.started {
			w.unitReads++
		}
		if w.terminalAfter > 0 && w.unitReads >= w.terminalAfter {
			w.state = "inactive"
		}
		for _, unit := range c.Args[1 : len(c.Args)-1] {
			active, file, job, inv, result, exit := "inactive", "disabled", "0", f.invocation, "success", "0"
			if strings.HasSuffix(unit, ".timer") && f.active && recoveryHas(recoveryPortfolioTimers, unit) {
				active, file = "active", "enabled"
			}
			if w.started && unit == "aiql-portfolio-paper-tick.service" {
				active, inv, result, exit = w.state, w.invocation, w.result, w.exit
			}
			blocks = append(blocks, fmt.Sprintf("Id=%s\nLoadState=loaded\nUnitFileState=%s\nActiveState=%s\nJob=%s\nInvocationID=%s\nResult=%s\nExecMainStatus=%s", unit, file, active, job, inv, result, exit))
		}
		return CommandResult{Stdout: []byte(strings.Join(blocks, "\n\n"))}, true
	}
	if strings.Contains(text, "paper-control deferred-wake") {
		if f.locks.Owned(filepath.Join(f.r.host, "agent-paper-safety.lock")) {
			f.t.Fatal("receipt read holds safety mutex")
		}
		w.reads++
		binding := recoveryObject{}
		for _, key := range repairBindingKeys {
			binding[key] = f.r.ownedGate[key]
		}
		receipt := recoveryObject{"status": "deferred_control", "binding": binding, "gate_nonce": f.r.ownedGate["nonce"], "gate_stamp_ns": f.r.ownedGate["owned_stamp_ns"], "invocation_id": w.invocation, "observed_at": f.now.Format(time.RFC3339Nano), "transaction_authority": false, "work_started": false, "live_effect": "none"}
		if w.receiptChange != nil {
			w.receiptChange(receipt)
		}
		if w.afterReceipt != nil {
			w.afterReceipt()
		}
		return recoveryTestObject(receipt), true
	}
	return CommandResult{}, false
}

func TestRecoveryResumeAcceptsOnlyDurableZeroWorkTickReceipt(t *testing.T) {
	for _, delayed := range []bool{false, true} {
		t.Run(fmt.Sprint(delayed), func(t *testing.T) {
			w := newRecoveryWakeFixture(t)
			if delayed {
				w.state = "active"
				w.terminalAfter = 4
			}
			result, err := w.f.r.Execute(context.Background(), w.f.request("resume", nil))
			if err != nil || result["status"] != "portfolio_resumed" || !w.f.active || w.reads != 1 || recoveryExists(w.f.r.gate) {
				t.Fatalf("%v %v reads=%d", result, err, w.reads)
			}
			w.f.assertClean()
		})
	}
}

func TestRecoveryResumeRejectsWrongReceiptAndPreservesGate(t *testing.T) {
	for _, which := range []string{"nonce", "stamp", "binding", "invocation", "authority", "work", "stale", "future", "status", "live", "missing_field"} {
		t.Run(which, func(t *testing.T) {
			w := newRecoveryWakeFixture(t)
			w.receiptChange = func(r recoveryObject) {
				switch which {
				case "nonce":
					r["gate_nonce"] = strings.Repeat("f", 32)
				case "stamp":
					r["gate_stamp_ns"] = 1
				case "binding":
					recoveryMap(r["binding"])["program_sha256"] = strings.Repeat("f", 64)
				case "invocation":
					r["invocation_id"] = strings.Repeat("f", 32)
				case "authority":
					r["transaction_authority"] = true
				case "work":
					r["work_started"] = true
				case "stale":
					r["observed_at"] = w.f.now.Add(-91 * time.Second).Format(time.RFC3339Nano)
				case "future":
					r["observed_at"] = w.f.now.Add(3 * time.Second).Format(time.RFC3339Nano)
				case "status":
					r["status"] = "succeeded"
				case "live":
					r["live_effect"] = "unknown"
				case "missing_field":
					delete(r, "work_started")
				}
			}
			_, err := w.f.r.Execute(context.Background(), w.f.request("resume", nil))
			recoveryWantCode(t, err, "portfolio_deferred_wake_unverified")
			if w.f.active || !recoveryExists(w.f.r.gate) {
				t.Fatal("unsafe rollback or gate cleared")
			}
		})
	}
}

func TestRecoveryResumeRejectsWakeChangesDuringReceiptAndAtCAS(t *testing.T) {
	for _, which := range []string{"foreign_service", "new_tick", "gate_touch", "nonzero_exit", "failed", "missing_invocation"} {
		t.Run(which, func(t *testing.T) {
			w := newRecoveryWakeFixture(t)
			switch which {
			case "foreign_service":
				w.afterReceipt = func() { w.f.invocation = "foreign" }
			case "new_tick":
				w.afterReceipt = func() { w.invocation = strings.Repeat("f", 32) }
			case "gate_touch":
				w.afterReceipt = func() { w.f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("foreign safety")) }
			case "nonzero_exit":
				w.exit = "1"
			case "failed":
				w.state = "failed"
			case "missing_invocation":
				w.invocation = ""
			}
			_, err := w.f.r.Execute(context.Background(), w.f.request("resume", nil))
			if err == nil || w.f.active || !recoveryExists(w.f.r.gate) {
				t.Fatalf("accepted %s: %v", which, err)
			}
		})
	}
}

func TestRecoveryResumeWakeWaitIsBoundedAndSafetyIsAvailable(t *testing.T) {
	w := newRecoveryWakeFixture(t)
	w.state = "active"
	ctx, cancel := context.WithTimeout(context.Background(), 100*time.Millisecond)
	defer cancel()
	_, err := w.f.r.Execute(ctx, w.f.request("resume", nil))
	if err == nil || w.f.active || w.reads != 0 || !recoveryExists(w.f.r.gate) {
		t.Fatalf("%v reads=%d", err, w.reads)
	}
	if w.f.locks.Owned(filepath.Join(w.f.r.host, "agent-paper-safety.lock")) {
		t.Fatal("safety mutex leaked")
	}
}

type recoveryContendedLocks struct{}

func (recoveryContendedLocks) Lock(context.Context, string, time.Duration) (Unlock, error) {
	return nil, fail("control_lock_busy")
}

func TestRecoveryObserveIsReadOnlyDuringActivePaperAndBusyIsUnknown(t *testing.T) {
	f := newRecoveryFixture(t)
	f.active = true
	f.positions = 1
	f.pending = true
	result, err := f.r.Observe(context.Background())
	if err != nil || result["status"] != "observed" || result["current_total_contracts"] != int64(1) || result["safe_for_resume"] != false {
		t.Fatalf("%v %v", result, err)
	}
	f.assertNoToggle()
	for _, c := range f.calls {
		if strings.Contains(strings.Join(c.Args, " "), "paper-portfolio reconcile") {
			t.Fatal("Observe reconciled")
		}
	}
	f.assertClean()
	f.calls = nil
	f.r.cfg.Locks = recoveryContendedLocks{}
	result, err = f.r.Observe(context.Background())
	if err != nil || result["status"] != "unknown" || result["reason"] != "recovery_control_busy" || len(f.calls) != 0 {
		t.Fatalf("busy observation %v %v", result, err)
	}
}

func TestRecoveryObserveRejectsGateOrLedgerChangedDuringSnapshot(t *testing.T) {
	for _, which := range []string{"gate", "ledger", "service", "binding", "busy"} {
		t.Run(which, func(t *testing.T) {
			f := newRecoveryFixture(t)
			f.active = true
			f.before = func(c Command) {
				if strings.Contains(strings.Join(c.Args, " "), "simulation-snapshot") {
					if f.locks.Owned(filepath.Join(f.r.host, "portfolio-runtime.lock")) || f.locks.Owned(filepath.Join(f.r.host, "agent-paper-safety.lock")) {
						t.Fatal("Observe snapshot blocks risk or safety")
					}
					switch which {
					case "gate":
						f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("safety"))
					case "ledger":
						f.pending = true
					case "service":
						f.invocation = "safety-occurred"
					case "binding":
						f.write("paper/workspace/automation/agent-paper-broker-context.json", []byte(`{"changed":true}`))
					case "busy":
						f.r.cfg.Locks = recoveryContendedLocks{}
					}
				}
			}
			result, err := f.r.Observe(context.Background())
			want := "portfolio_observation_changed"
			if which == "busy" {
				want = "recovery_control_busy"
			}
			if err != nil || result["status"] != "unknown" || result["reason"] != want {
				t.Fatal("accepted concurrent "+which, result, err)
			}
			f.assertNoToggle()
			f.assertClean()
		})
	}
}

func TestRecoveryResumeDoesNotDeleteReplacedGateWithSameBytesAndMtime(t *testing.T) {
	w := newRecoveryWakeFixture(t)
	var replacement []byte
	w.afterReceipt = func() {
		raw, err := os.ReadFile(w.f.r.gate)
		if err != nil {
			t.Fatal(err)
		}
		info, err := os.Stat(w.f.r.gate)
		if err != nil {
			t.Fatal(err)
		}
		replacement = raw
		temporary := w.f.r.gate + ".foreign"
		if err = os.WriteFile(temporary, raw, 0600); err != nil {
			t.Fatal(err)
		}
		if err = os.Chtimes(temporary, info.ModTime(), info.ModTime()); err != nil {
			t.Fatal(err)
		}
		if err = os.Rename(temporary, w.f.r.gate); err != nil {
			t.Fatal(err)
		}
	}
	_, err := w.f.r.Execute(context.Background(), w.f.request("resume", nil))
	recoveryWantCode(t, err, "safety_gate_changed")
	actual, readErr := os.ReadFile(w.f.r.gate)
	if readErr != nil || string(actual) != string(replacement) || w.f.active {
		t.Fatal("replacement gate cleared or timers active", readErr)
	}
}

func TestRecoveryResumeUsesInjectedClockAcrossRealSQLiteWakeReceipt(t *testing.T) {
	w := newRecoveryWakeFixture(t)
	f := w.f
	ctx := context.Background()
	release := "portfolio-rehearsal-fixed-clock"
	raw, err := os.ReadFile(f.r.contextPath)
	if err != nil {
		t.Fatal(err)
	}
	c, err := recoveryJSON(raw)
	if err != nil {
		t.Fatal(err)
	}
	c["operational_release_id"] = release
	f.write("paper/runtime/agent-paper-runtime-context.json", recoveryCanonical(c))
	f.write("paper/workspace/automation/runtime-control/contexts/"+release+"-portfolio-program.json", []byte(`{"task_id":"fixture-portfolio"}`))
	contextSHA, err := recoveryDigest(f.r.contextPath)
	if err != nil {
		t.Fatal(err)
	}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: filepath.Join(t.TempDir(), "real-wake.sqlite3")})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	if err = store.InitializePortfolioRehearsalRelease(ctx, opsruntime.PortfolioRehearsalReleaseInput{ReleaseID: release, ContextPath: "workspace/context/fixed-clock.json", ContextSHA256: contextSHA, At: f.now}); err != nil {
		t.Fatal(err)
	}
	w.afterEnable = func() {
		stamp, ok := recoveryInt(f.r.ownedGate["owned_stamp_ns"])
		if !ok || stamp != f.now.UnixNano() {
			t.Fatal("Gate used wall clock instead of injected clock")
		}
		receipt := opsruntime.DeferredControlWake{Status: "deferred_control", Binding: Binding{ReleaseID: release, ContextSHA256: contextSHA, ProgramSHA256: strings.Repeat("b", 64), ImageDigest: f.image}, GateNonce: recoveryString(f.r.ownedGate, "nonce"), GateStampNS: stamp, InvocationID: w.invocation, ObservedAt: f.now, LiveEffect: "none"}
		if err := store.RecordDeferredControlWake(ctx, receipt); err != nil {
			t.Fatalf("real Store rejected fixed-clock wake: %v", err)
		}
	}
	f.override = func(command Command) (CommandResult, bool) {
		text := strings.Join(command.Args, " ")
		if strings.Contains(text, "paper-portfolio status") {
			return recoveryTestObject(recoveryObject{"status": "observed", "release_id": release, "program_sha256": strings.Repeat("b", 64), "pending_order": false, "day_lane_flat": true, "multi_day_held": false, "simulation": true, "live_effect": "none"}), true
		}
		if strings.Contains(text, "paper-control deferred-wake") {
			receipt, found, err := store.DeferredControlWake(ctx, recoveryString(f.r.ownedGate, "nonce"), w.invocation)
			if err != nil || !found {
				t.Fatal("real receipt unavailable", err)
			}
			w.reads++
			return recoveryTestObject(receipt), true
		}
		return w.run(command)
	}
	result, err := f.r.Execute(ctx, f.request("resume", recoveryObject{"release_id": release}))
	if err != nil || result["status"] != "portfolio_resumed" || w.reads != 1 || recoveryExists(f.r.gate) {
		t.Fatal(result, err, w.reads)
	}
}
