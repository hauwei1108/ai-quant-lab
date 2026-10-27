package papercontrol

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestTrialCommitCleanupNeverRollsBackOrRestartsOwnerPause(t *testing.T) {
	for _, scenario := range []string{"disk_failure", "crash", "owner_pause", "held_position"} {
		t.Run(scenario, func(t *testing.T) {
			p := newDeploymentFixture(t)
			failed := false
			p.d.pendingRemove = func(path string) error {
				if !failed {
					failed = true
					if scenario == "crash" {
						panic("lost Host after gate removal")
					}
					return errors.New("private disk failure")
				}
				return os.Remove(path)
			}
			if scenario == "crash" {
				func() {
					defer func() {
						if recover() == nil {
							t.Fatal("missing crash")
						}
					}()
					_, _ = p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
				}()
			} else {
				result, err := p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
				if err == nil || result["committed"] != true || result["cleanup_required"] != true {
					t.Fatal(result, err)
				}
			}
			if recoveryExists(p.d.gate) || p.applies != 1 || p.records != 1 {
				t.Fatal("commit rolled back")
			}
			for _, name := range recoveryTrialTimers {
				if !p.timers[strings.TrimSuffix(name, ".timer")] {
					t.Fatal("protection stopped")
				}
			}
			if scenario == "owner_pause" {
				p.paused()
				p.f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("Owner safety gate\n"))
			}
			if scenario == "held_position" {
				p.f.positions = 1
			}
			p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
			p.f.calls = nil
			releases, applies := p.releases, p.applies
			result, err := p.d.RecoverRelease(context.Background(), recoveryTestImage)
			if scenario == "held_position" {
				if err == nil || result["committed"] != true || !recoveryExists(p.d.pendingPath) {
					t.Fatal(result, err)
				}
			} else if err != nil || result["cleanup_required"] != false || recoveryExists(p.d.pendingPath) {
				t.Fatal(result, err)
			}
			if p.releases != releases || p.applies != applies {
				t.Fatal("cleanup released or applied the Paper image")
			}
			for _, c := range p.f.calls {
				if c.Name == "systemctl" && recoveryHas([]string{"enable", "disable", "stop", "start", "daemon-reload"}, c.Args[0]) {
					t.Fatal("cleanup mutated protection", c.Args)
				}
			}
			if recoveryExists(p.d.gate) != (scenario == "owner_pause") {
				t.Fatal("Owner Gate changed")
			}
		})
	}
}

func TestTrialCommitCrashBeforeGateRemovalRemainsRecoverablePaused(t *testing.T) {
	p := newDeploymentFixture(t)
	p.d.pendingWrite = func(path string, raw []byte) error {
		if err := p.d.write(path, raw); err != nil {
			return err
		}
		value, _ := recoveryJSON(raw)
		if value["commit_proof"] != nil {
			panic("Host died before commit Gate removal")
		}
		return nil
	}
	func() {
		defer func() {
			if recover() == nil {
				t.Fatal("missing crash")
			}
		}()
		_, _ = p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
	}()
	p.d.pendingWrite = nil
	pending, _ := p.d.pending()
	if p.d.committed(pending) || !recoveryExists(p.d.gate) {
		t.Fatal("precommit mislabeled")
	}
	p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
	result, err := p.d.RecoverRelease(context.Background(), recoveryTestImage)
	if err != nil || result["original_restored"] != true || result["resume_required"] != true {
		t.Fatal(result, err)
	}
	p.assertNoRisk(t)
}

func TestUnknownTrialSwitchRestoresOriginalTrialContextWithoutRetiringIt(t *testing.T) {
	p := newDeploymentFixture(t)
	original := recoveryCanonical(newTrialFixture(t).header)
	for _, dir := range []string{p.d.runtime, p.d.mirror} {
		_ = os.Remove(filepath.Join(dir, deploymentContexts[0]))
		if err := repairWrite(filepath.Join(dir, deploymentContexts[1]), original); err != nil {
			t.Fatal(err)
		}
	}
	p.paused()
	for _, name := range recoveryTrialTimers {
		p.timers[strings.TrimSuffix(name, ".timer")] = true
	}
	loseUpgradeResponse(p, "paper-trial admit")
	if _, err := p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest)); err == nil {
		t.Fatal("missing lost reply")
	}
	p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
	result, err := p.d.RecoverRelease(context.Background(), recoveryTestImage)
	if err != nil || result["original_restored"] != true || result["resume_required"] != true {
		t.Fatal(result, err)
	}
	for _, dir := range []string{p.d.runtime, p.d.mirror} {
		actual, _ := os.ReadFile(filepath.Join(dir, deploymentContexts[1]))
		if string(actual) != string(original) {
			t.Fatal("Trial Context not preserved")
		}
	}
	p.assertNoRisk(t)
}
