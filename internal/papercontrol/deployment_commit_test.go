package papercontrol

import (
	"context"
	"errors"
	"path/filepath"
	"strings"
	"testing"
)

func TestPairedPostCommitCleanupFailureNeverStopsProtectionOrRestartsOwnerPause(t *testing.T) {
	for _, kind := range []string{"disk_failure", "crash_after_commit", "owner_pause"} {
		t.Run(kind, func(t *testing.T) {
			p, host, raw := newUpgradeFixture(t)
			fault := true
			p.d.installerFactory = func(cfg Config) (*Installer, error) {
				i, err := NewInstaller(cfg)
				if err != nil {
					return nil, err
				}
				remove := i.removeFile
				i.removeFile = func(path string) error {
					if fault && strings.HasPrefix(filepath.Base(path), "before-") {
						fault = false
						if kind == "crash_after_commit" {
							panic("process loss after admission gate removal")
						}
						return errors.New("isolated cleanup disk failure")
					}
					return remove(path)
				}
				return i, nil
			}
			if kind == "crash_after_commit" {
				func() {
					defer func() {
						if recover() == nil {
							t.Fatal("expected process loss")
						}
					}()
					_, _ = p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
				}()
			} else {
				result, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
				if err == nil || result["committed"] != true || result["cleanup_required"] != true {
					t.Fatal(result, err)
				}
			}
			if !p.timers["aiql-portfolio-paper-tick"] || recoveryExists(p.d.gate) || p.releases != 1 {
				t.Fatal("postcommit failure stopped protection or rolled back")
			}
			if kind == "owner_pause" {
				p.paused()
				p.f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("go_paper_safety_in_progress\n"))
			} else {
				p.f.positions = 1
				p.f.dayHeld = true
			}
			p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
			p.f.calls = nil
			result, err := p.d.RecoverUpgrade(context.Background(), host.bundle, host.config, raw)
			if err != nil || result["status"] != "paper_commit_cleanup_completed" || p.releases != 1 || p.timers["aiql-portfolio-paper-tick"] != (kind != "owner_pause") {
				t.Fatal(result, err)
			}
			for _, c := range p.f.calls {
				if c.Name == "systemctl" && recoveryHas([]string{"enable", "disable", "stop", "start", "daemon-reload"}, c.Args[0]) {
					t.Fatal("committed cleanup mutated scheduler", c.Args)
				}
			}
			if (kind == "owner_pause") != recoveryExists(p.d.gate) {
				t.Fatal("cleanup changed Owner gate")
			}
		})
	}
}
func TestPairedCrashBeforeGateRemovalIsRecoverablePausedAndNotCommitted(t *testing.T) {
	p, host, raw := newUpgradeFixture(t)
	fault := true
	p.d.pendingWrite = func(path string, raw []byte) error {
		if err := p.d.write(path, raw); err != nil {
			return err
		}
		value, _ := recoveryJSON(raw)
		if fault && value["commit_proof"] != nil {
			fault = false
			panic("process loss before admission gate removal")
		}
		return nil
	}
	func() {
		defer func() {
			if recover() == nil {
				t.Fatal("expected process loss")
			}
		}()
		_, _ = p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
	}()
	pending, _ := p.d.pending()
	if d := p.d; d.committed(pending) || !recoveryExists(d.gate) {
		t.Fatal("precommit crash mislabeled committed")
	}
	p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
	result, err := p.d.RecoverUpgrade(context.Background(), host.bundle, host.config, raw)
	if err != nil || result["status"] != "paper_upgrade_recovered_paused" || result["resume_required"] != true {
		t.Fatal(result, err)
	}
	p.assertNoRisk(t)
}
func TestPairedCommitRecordFailureRecordsAbortBeforeRemovingGate(t *testing.T) {
	p, host, raw := newUpgradeFixture(t)
	fault := true
	p.d.pendingWrite = func(path string, raw []byte) error {
		if err := p.d.write(path, raw); err != nil {
			return err
		}
		value, _ := recoveryJSON(raw)
		if fault && value["commit_proof"] != nil {
			fault = false
			return fail("injected_commit_persist_failure")
		}
		return nil
	}
	result, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
	if err == nil || result["original_restored"] != true || p.releases != 2 {
		t.Fatal(result, err)
	}
}
