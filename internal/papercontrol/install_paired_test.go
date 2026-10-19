package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestInstallIdenticalUnitsAreReadOnlyWithActivePaper(t *testing.T) {
	p := newInstallFixture(t)
	daily, trial := installerPlans(t)
	if _, err := p.i.InstallUnits(context.Background(), daily, trial); err != nil {
		t.Fatal(err)
	}
	p.states["aiql-portfolio-paper-tick.timer"] = map[string]string{"UnitFileState": "enabled", "ActiveState": "active"}
	p.calls = nil
	result, err := p.i.InstallUnits(context.Background(), daily, trial)
	if err != nil || result.Status != "paper_units_unchanged" || len(p.calls) != 0 {
		t.Fatal(result, err, p.calls)
	}
}
func TestInstallIdenticalBundleAfterPairedParameterResetDoesNotPausePaper(t *testing.T) {
	p := newInstallFixture(t)
	if _, err := p.i.InstallBundle(context.Background(), p.bundle, p.config); err != nil {
		t.Fatal(err)
	}
	p.states["aiql-portfolio-paper-tick.timer"] = map[string]string{"UnitFileState": "enabled", "ActiveState": "active"}
	p.calls = nil
	result, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
	if err != nil || result.Status != "host_control_unchanged" {
		t.Fatal(result, err)
	}
	for _, c := range p.calls {
		if c.Name == "systemctl" {
			t.Fatal("identical bundle changed scheduler", c.Args)
		}
	}
}
func TestInstallRetiresRecoverySchedulesAndRollsBackTheirOriginalFiles(t *testing.T) {
	for _, failure := range []bool{false, true} {
		t.Run(map[bool]string{false: "retire", true: "reload_failure"}[failure], func(t *testing.T) {
			p := newInstallFixture(t)
			before := p.snapshot()
			p.reloadFailure = failure
			_, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
			if failure {
				if err == nil {
					t.Fatal("missing reload failure")
				}
				p.assertRestored(before)
				return
			}
			if err != nil {
				t.Fatal(err)
			}
			for _, name := range retiredRecoveryUnits {
				path, _ := p.i.target("/etc/systemd/system/" + name)
				if recoveryExists(path) {
					t.Fatal("retired schedule remains", name)
				}
				stopped := false
				for _, c := range p.calls {
					if c.Name == "systemctl" && c.Args[len(c.Args)-1] == name && recoveryHas([]string{"disable", "stop"}, c.Args[0]) {
						stopped = true
					}
				}
				if !stopped {
					t.Fatal("retired schedule not explicitly stopped", name)
				}
			}
		})
	}
}
func TestInstallPairedBackupSurvivesUntilExactTransactionFinalizes(t *testing.T) {
	for _, commit := range []bool{true, false} {
		t.Run(map[bool]string{true: "commit", false: "rollback"}[commit], func(t *testing.T) {
			p := newInstallFixture(t)
			before := p.snapshot()
			sha := strings.Repeat("e", 64)
			p.i.pairedRequest = sha
			unlock, err := p.i.cfg.Locks.Lock(context.Background(), filepath.Join(p.i.state, "control.lock"), 0)
			if err != nil {
				t.Fatal(err)
			}
			defer unlock()
			if _, err = p.i.InstallBundle(context.Background(), p.bundle, p.config); err != nil {
				t.Fatal(err)
			}
			if !recoveryExists(p.i.pending) {
				t.Fatal("paired binary backup prematurely removed")
			}
			if err = p.i.finishPaired(strings.Repeat("f", 64)); err == nil {
				t.Fatal("foreign transaction finalized")
			}
			if commit {
				if err = p.i.finishPaired(sha); err != nil {
					t.Fatal(err)
				}
			} else {
				if err = p.i.rollbackPaired(context.Background(), sha); err != nil {
					t.Fatal(err)
				}
				p.assertRestored(before)
			}
			if recoveryExists(p.i.pending) {
				t.Fatal("terminal pending remains")
			}
		})
	}
}
func TestInstallDirectoryPermissionsRestoreAfterFailure(t *testing.T) {
	p := newInstallFixture(t)
	if err := os.MkdirAll(p.i.state, 0700); err != nil {
		t.Fatal(err)
	}
	before, err := installDirectoryState(p.i.state)
	if err != nil {
		t.Fatal(err)
	}
	p.reloadFailure = true
	if _, err = p.i.InstallBundle(context.Background(), p.bundle, p.config); err == nil {
		t.Fatal("missing failure")
	}
	after, err := installDirectoryState(p.i.state)
	if err != nil || before != after {
		t.Fatal(before, after, err)
	}
}
