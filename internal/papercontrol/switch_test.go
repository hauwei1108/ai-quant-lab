package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestDeploymentTrialSwitchConcreteAdapterAndReplay(t *testing.T) {
	p := newDeploymentFixture(t)
	result, err := p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
	if err != nil || result["configured"] != true || result["status"] != "configured_for_one_trial_day" {
		t.Fatal(result, err)
	}
	if p.applies != 1 || p.records != 1 || len(p.mounts) != 5 || p.releases != 0 {
		t.Fatal(p.applies, p.records, p.mounts)
	}
	result, err = p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
	if err != nil || result["idempotent_replay"] != true || p.applies != 1 || p.records != 1 {
		t.Fatal(result, err)
	}
	for name, active := range p.timers {
		if active != recoveryHas(recoveryTrialTimers, name+".timer") {
			t.Fatal(name, active)
		}
	}
	if recoveryExists(p.d.pendingPath) {
		t.Fatal("pending remains")
	}
}
func TestDeploymentSwitchFailureRestoresCompleteOldTimerSet(t *testing.T) {
	for _, phase := range []string{"apply", "admit", "timer", "record", "control"} {
		t.Run(phase, func(t *testing.T) {
			p := newDeploymentFixture(t)
			before, err := p.d.snapshot(context.Background(), false)
			if err != nil {
				t.Fatal(err)
			}
			p.failure = phase
			result, err := p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
			if recoveryHas([]string{"admit", "record", "control"}, phase) {
				if !deploymentUnsafeError(err) || result["original_restored"] != false || !recoveryExists(p.d.gate) || !recoveryExists(p.d.pendingPath) {
					t.Fatal(result, err)
				}
				p.assertNoRisk(t)
				return
			}
			if err == nil || result["original_restored"] != true {
				t.Fatal(result, err)
			}
			after, err := p.d.snapshot(context.Background(), false)
			if err != nil || !recoveryEqual(before, after) {
				t.Fatalf("restore mismatch %v", err)
			}
			if recoveryExists(p.d.pendingPath) {
				t.Fatal("pending remains")
			}
		})
	}
}
func TestDeploymentSwitchUnsafeBrokerRetainsExitContextAndGate(t *testing.T) {
	p := newDeploymentFixture(t)
	original, _ := os.ReadFile(p.f.r.contextPath)
	p.positionAtPause()
	result, err := p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
	if err == nil || result["status"] != "recovery_required" || !recoveryExists(p.d.gate) || !recoveryExists(p.d.pendingPath) {
		t.Fatal(result, err)
	}
	raw, _ := os.ReadFile(p.f.r.contextPath)
	if string(raw) != string(original) {
		t.Fatal("lost exit context")
	}
	p.assertNoRisk(t)
	if p.applies != 0 {
		t.Fatal("applied before zero proof")
	}
}
func TestDeploymentReleaseRecoveryResolvesStorageAliasInAFreshProcess(t *testing.T) {
	p := newDeploymentFixture(t)
	alias, target := p.d.paper, filepath.Join(p.d.cfg.Root, "operational")
	if err := os.Rename(alias, target); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, alias); err != nil {
		t.Skipf("directory symlinks unavailable: %v", err)
	}
	p.crash = "record"
	func() {
		defer func() {
			if recover() == nil {
				t.Fatal("expected crash")
			}
		}()
		_, _ = p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
	}()
	// A new Host invocation starts from the configured alias, not from the
	// crashed process's canonicalized paths.
	fresh, err := NewDeployment(p.d.cfg)
	if err != nil || fresh.paper != alias {
		t.Fatal(err)
	}
	fresh.processStopped = func(recoveryObject) (bool, error) { return true, nil }
	p.d = fresh
	result, err := fresh.RecoverRelease(context.Background(), recoveryTestImage)
	if err != nil || result["original_restored"] != true || recoveryExists(fresh.pendingPath) {
		t.Fatal(result, err)
	}
	p.assertNoRisk(t)
}
func TestDeploymentSwitchResponseLossRequiresRecoveryWithoutReplayingAudit(t *testing.T) {
	p := newDeploymentFixture(t)
	p.crash = "record"
	func() {
		defer func() {
			if recover() == nil {
				t.Fatal("expected crash")
			}
		}()
		_, _ = p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
	}()
	result, err := p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
	if err == nil || p.applies != 1 || p.records != 0 || !recoveryExists(p.d.pendingPath) || !recoveryExists(p.d.gate) {
		t.Fatal(result, err, p.applies, p.records)
	}
	p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
	result, err = p.d.RecoverRelease(context.Background(), recoveryTestImage)
	if err != nil || result["original_restored"] != true || result["resume_required"] != true || p.records != 0 || recoveryExists(p.d.pendingPath) {
		t.Fatal(result, err)
	}
	p.assertNoRisk(t)
}
func TestDeploymentSwitchRejectsCandidateTamperingBeforePause(t *testing.T) {
	for _, which := range []string{"asset", "acceptance", "missing", "window", "capability"} {
		t.Run(which, func(t *testing.T) {
			p := newDeploymentFixture(t)
			directory := filepath.Join(p.d.candidates, "paper-test", strings.Repeat("1", 32))
			switch which {
			case "asset":
				paths, _ := filepath.Glob(filepath.Join(directory, "assets/*"))
				_ = os.WriteFile(paths[0], []byte("changed"), 0600)
			case "acceptance":
				_ = os.WriteFile(filepath.Join(directory, "attestation/finalized.json"), []byte(`{"state":"not_verified"}`), 0600)
			case "missing":
				p.trialRequest["strategy_id"] = "absent"
			case "window":
				p.trialRequest["trial_date"] = "2026-10-01"
			case "capability":
				p.failure = "capability"
			}
			_, err := p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
			if err == nil || p.applies != 0 || recoveryExists(p.d.pendingPath) {
				t.Fatal("invalid candidate accepted", err)
			}
			for _, c := range p.f.calls {
				if c.Name == "systemctl" && c.Args[0] == "disable" {
					t.Fatal("paused before precheck")
				}
			}
		})
	}
}
