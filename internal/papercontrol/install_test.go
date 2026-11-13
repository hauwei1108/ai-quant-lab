package papercontrol

import (
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

type installFixture struct {
	t                             *testing.T
	i                             *Installer
	root, bundle, config          string
	states                        map[string]map[string]string
	calls                         []Command
	reloadFailure, crash, foreign bool
	selfCheckBad                  bool
	syntaxBad                     bool
	startFailure                  string // the unit whose next `systemctl start` activates it yet exits non-zero, once
	stopIgnored                   string // a unit whose `systemctl stop` returns 0 but leaves it active
	refused                       string // a unit whose `systemctl enable` and `restart` exit non-zero and change nothing
	revision, selfRevision        string
	reloads                       int
	binary                        []byte
}

func installerPlan(t *testing.T) []byte {
	t.Helper()
	root := os.Getenv("AIQL_VALIDATION_REPOSITORY_ROOT")
	if root == "" {
		_, source, _, _ := runtime.Caller(0)
		root = filepath.Clean(filepath.Join(filepath.Dir(source), "../.."))
		if _, err := os.Stat(filepath.Join(root, "workspace/automation/definitions/paper-day-plan-4.0.0.yaml")); err != nil {
			cwd, e := os.Getwd()
			if e != nil {
				t.Fatal(e)
			}
			root = filepath.Clean(filepath.Join(cwd, "../.."))
		}
	}
	daily, err := os.ReadFile(filepath.Join(root, "workspace/automation/definitions/paper-day-plan-4.0.0.yaml"))
	if err != nil {
		t.Fatal(err)
	}
	return daily
}

// The fixture bundle targets the architecture the tests run on, as a real
// bundle built for this host would; the other one is the wrong machine.
func controlMachines() (own, other uint16) {
	if runtime.GOARCH == "arm64" {
		return 183, 62
	}
	return 62, 183
}
func fixtureControlELF() []byte {
	raw := make([]byte, 64)
	copy(raw, []byte{0x7f, 'E', 'L', 'F', 2, 1, 1})
	binary.LittleEndian.PutUint16(raw[16:18], 2)
	own, _ := controlMachines()
	binary.LittleEndian.PutUint16(raw[18:20], own)
	return append(raw, []byte("binary\r\nexact\x00bytes")...)
}
func newInstallFixture(t *testing.T) *installFixture {
	t.Helper()
	p := &installFixture{t: t, root: t.TempDir(), bundle: t.TempDir(), states: map[string]map[string]string{}, binary: fixtureControlELF(), revision: strings.Repeat("a", 64), selfRevision: strings.Repeat("a", 64)}
	cfg := Config{Root: filepath.Join(p.root, "srv/aiql"), StateDir: filepath.Join(p.root, "var/lib/aiql-host"), Locks: &recoveryTestLocks{held: map[string]int{}}, Runner: recoveryTestRunner(p.run), Configuration: map[string]string{"install_root": p.root, "systemd_dir": filepath.Join(p.root, "etc/systemd/system"), "runtime_state_dir": filepath.Join(p.root, "var/lib/aiql")}}
	var err error
	p.i, err = NewInstaller(cfg)
	if err != nil {
		t.Fatal(err)
	}
	daily := installerPlan(t)
	for name := range installBundleSources {
		if name == "host-control-build.json" {
			continue
		}
		raw := []byte("#!/bin/bash\nexit 0\n")
		switch {
		case name == "aiql-agent-paper":
			raw = p.binary
		case strings.HasSuffix(name, ".py"):
			raw = []byte("pass\n")
		case strings.HasSuffix(name, ".timer") || strings.HasSuffix(name, ".service"):
			raw = []byte("[Unit]\nDescription=fixture\n")
		case name == filepath.Base(InstalledDailyPlan):
			raw = daily
		}
		p.write(filepath.Join(p.bundle, name), raw)
	}
	p.manifest()
	p.config = filepath.Join(p.bundle, "host-control.conf")
	p.write(p.config, []byte("PROJECT_NAME='fixture'\nCONTROL_BUNDLE_SHA256='"+strings.Repeat("c", 64)+"'\nSECRETS_DIR='/etc/aiql/secrets'\n"))
	for _, target := range installRetired {
		path, _ := p.i.target(target)
		p.write(path, []byte("old-control-entry\n"))
	}
	for _, target := range []string{"/usr/local/bin/aiql-agent-paper", "/etc/aiql/host-control.conf"} {
		path, _ := p.i.target(target)
		p.write(path, []byte("old-program-or-config\n"))
	}
	// The host ran the previous bundle: every unit the install retires exists.
	for _, name := range append(append(deploymentUnitFiles(), retiredRecoveryUnits...), "aiql-watchdog.service", "aiql-watchdog.timer", bootSecretsUnit) {
		path, _ := p.i.target("/etc/systemd/system/" + name)
		p.write(path, []byte("[Unit]\nDescription=old "+name+"\n"))
	}
	p.states["aiql-watchdog.timer"] = map[string]string{"UnitFileState": "enabled", "ActiveState": "inactive"}
	return p
}
func (p *installFixture) write(path string, raw []byte) {
	p.t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0755); err != nil {
		p.t.Fatal(err)
	}
	if err := os.WriteFile(path, raw, 0600); err != nil {
		p.t.Fatal(err)
	}
}
func (p *installFixture) manifest() {
	p.t.Helper()
	files := map[string]string{}
	for name := range installBundleSources {
		if name == "host-control-build.json" {
			continue
		}
		raw, err := os.ReadFile(filepath.Join(p.bundle, name))
		if err != nil {
			p.t.Fatal(err)
		}
		files[name] = recoveryHash(raw)
	}
	value := installBuild{Version: 1, Target: "linux/" + runtime.GOARCH, SourceRevision: p.revision, BinarySHA: files["aiql-agent-paper"], Files: files}
	p.write(filepath.Join(p.bundle, "host-control-build.json"), recoveryCanonical(value))
}
func (p *installFixture) run(_ context.Context, c Command) (CommandResult, error) {
	p.calls = append(p.calls, c)
	if c.Name == filepath.Join(p.bundle, "aiql-agent-paper") {
		arch := runtime.GOARCH
		if p.selfCheckBad {
			arch = "wrong64"
		}
		return recoveryTestObject(recoveryObject{"status": "ok", "os": "linux", "arch": arch, "source_revision": p.selfRevision, "transaction_authority": false, "live_effect": "none"}), nil
	}
	if c.Name == "bash" || c.Name == "python3" {
		if c.Name == "bash" && p.syntaxBad {
			return CommandResult{ExitCode: 2, Stderr: []byte("PRIVATE syntax error")}, nil
		}
		return CommandResult{}, nil
	}
	if c.Name != "systemctl" {
		p.t.Fatalf("unexpected install command %s %v", c.Name, c.Args)
	}
	switch c.Args[0] {
	case "show":
		blocks := []string{}
		missing := false
		for _, name := range c.Args[1:] {
			if strings.HasPrefix(name, "--property=") {
				continue
			}
			state := p.states[name]
			if state == nil {
				state = map[string]string{"UnitFileState": "disabled", "ActiveState": "inactive"}
			}
			path, _ := p.i.target("/etc/systemd/system/" + name)
			load := "loaded"
			if !recoveryExists(path) {
				load = "not-found"
				missing = true
			}
			blocks = append(blocks, fmt.Sprintf("Id=%s\nLoadState=%s\nUnitFileState=%s\nActiveState=%s\nJob=0\nInvocationID=fixture", name, load, state["UnitFileState"], state["ActiveState"]))
		}
		code := 0
		if missing {
			code = 4
		}
		return CommandResult{ExitCode: code, Stdout: []byte(strings.Join(blocks, "\n\n"))}, nil
	case "enable", "disable", "start", "stop", "restart":
		name := c.Args[len(c.Args)-1]
		if path, _ := p.i.target("/etc/systemd/system/" + name); !recoveryExists(path) {
			// systemd: "Unit file <name> does not exist." and exit 1.
			return CommandResult{ExitCode: 1}, nil
		}
		state := p.states[name]
		if state == nil {
			state = map[string]string{"UnitFileState": "disabled", "ActiveState": "inactive"}
			p.states[name] = state
		}
		if name == p.refused && (c.Args[0] == "enable" || c.Args[0] == "restart") {
			return CommandResult{ExitCode: 1, Stderr: []byte("Failed to " + c.Args[0] + " unit.")}, nil
		}
		if c.Args[0] == "start" && name == p.startFailure {
			p.startFailure = ""
			state["ActiveState"] = "active"
			return CommandResult{ExitCode: 1, Stderr: []byte("Job for " + name + " failed.")}, nil
		}
		switch c.Args[0] {
		case "enable":
			state["UnitFileState"] = "enabled"
		case "disable":
			state["UnitFileState"] = "disabled"
		case "start", "restart":
			state["ActiveState"] = "active"
		case "stop":
			if name != p.stopIgnored {
				state["ActiveState"] = "inactive"
			}
		}
		return CommandResult{}, nil
	case "daemon-reload":
		p.reloads++
		if p.crash {
			p.crash = false
			panic("isolated process loss after replacement")
		}
		if p.foreign {
			path, _ := p.i.target("/usr/local/bin/aiql-agent-paper")
			p.write(path, []byte("foreign executable\n"))
			p.foreign = false
			return CommandResult{ExitCode: 1}, nil
		}
		if p.reloadFailure {
			p.reloadFailure = false
			return CommandResult{ExitCode: 1}, nil
		}
		return CommandResult{}, nil
	}
	p.t.Fatal("unknown systemctl action", c.Args)
	return CommandResult{}, nil
}
func (p *installFixture) systemctlCalls(unit string) []string {
	var actions []string
	for _, c := range p.calls {
		if c.Name == "systemctl" && len(c.Args) >= 2 && c.Args[len(c.Args)-1] == unit {
			actions = append(actions, c.Args[0])
		}
	}
	return actions
}
func (p *installFixture) snapshot() map[string]installFile {
	p.t.Helper()
	out := map[string]installFile{}
	for target := range p.i.allowedTargets() {
		path, _ := p.i.target(target)
		item, _, err := installReadFile(path)
		if err != nil {
			p.t.Fatal(err)
		}
		out[target] = item
	}
	return out
}
func (p *installFixture) assertRestored(before map[string]installFile) {
	p.t.Helper()
	after := p.snapshot()
	for path, expected := range before {
		if !installSame(after[path], expected) {
			p.t.Fatalf("not restored %s old=%+v new=%+v", path, expected, after[path])
		}
	}
	if recoveryExists(p.i.pending) {
		p.t.Fatal("pending remains after verified rollback")
	}
	dirs, _ := filepath.Glob(filepath.Join(p.i.state, "control-install-*"))
	if len(dirs) > 0 {
		p.t.Fatal("backup remains", dirs)
	}
}

func TestInstallUnitsDeriveOneNormalTimerAndRetainIndependentSafety(t *testing.T) {
	units, err := RenderUnits(installerPlan(t))
	if err != nil {
		t.Fatal(err)
	}
	normal := 0
	for name, item := range units {
		if item.Remove {
			continue
		}
		if strings.HasSuffix(name, ".timer") {
			normal++
			if name != "aiql-portfolio-paper-tick.timer" || !strings.Contains(string(item.Content), "08:15..59:00") || !strings.Contains(string(item.Content), "Persistent=false") {
				t.Fatal(name, string(item.Content))
			}
		}
		if strings.Contains(string(item.Content), "aiql-agent-paper-service") {
			t.Fatal("legacy wrapper retained")
		}
	}
	if normal != 1 {
		t.Fatal(normal)
	}
	for name, unit := range units {
		if unit.Remove || !strings.HasSuffix(name, ".service") || strings.Contains(name, "regime-shadow") {
			continue
		}
		raw := string(unit.Content)
		if strings.Count(raw, "ExecStopPost=") != 1 || !strings.Contains(raw, "ExecStopPost=/usr/local/bin/aiql-agent-paper finish-service ") || !strings.Contains(raw, " ${INVOCATION_ID}\nTimeoutStopSec=15s") || strings.Contains(raw, "cleanup-worker") {
			t.Fatal(raw)
		}
	}
	safety := string(units["aiql-portfolio-paper-failure-safety.service"].Content)
	if strings.Contains(safety, "decision-") || !strings.Contains(safety, "portfolio-safety") {
		t.Fatal(safety)
	}
	if !units["aiql-agent-paper-decision-premarket.timer"].Remove || !units["aiql-agent-paper-session.service"].Remove || !units["aiql-qualified-paper-trial-eod.service"].Remove || !units["aiql-qualified-paper-trial-session.timer"].Remove {
		t.Fatal("legacy timer retained")
	}
	// The whole installed trading set: one tick timer, the tick, the signal
	// worker it dispatches and the failure safety. Nothing is dispatched at 11:00 and no regime-shadow
	// worker remains; the retired units are removed at install.
	installed := []string{}
	for name, unit := range units {
		if !unit.Remove {
			installed = append(installed, name)
		}
	}
	slices.Sort(installed)
	if !slices.Equal(installed, []string{paperday.SignalUnit + ".service", "aiql-portfolio-paper-failure-safety.service", "aiql-portfolio-paper-tick.service", "aiql-portfolio-paper-tick.timer"}) {
		t.Fatal("installed trading units", installed)
	}
	signal := string(units[paperday.SignalUnit+".service"].Content)
	if !strings.Contains(signal, " decide-signal") || strings.Contains(signal, "intraday") {
		t.Fatal(signal)
	}
	for _, retired := range []string{"aiql-agent-paper-regime-shadow.service", "aiql-agent-paper-decision-premarket.service", "aiql-agent-paper-decision-intraday.service"} {
		if !units[retired].Remove {
			t.Fatal("retired worker kept", retired)
		}
	}
	for name, unit := range units {
		if !unit.Remove && (strings.Contains(name, "intraday") || strings.Contains(name, "regime") || strings.Contains(string(unit.Content), "decide-intraday") || strings.Contains(string(unit.Content), "regime-shadow")) {
			t.Fatal("retired step installed", name)
		}
	}
}
func TestInstallBundleAtomicallyReplacesBinaryAndRetiresControlEntrypoints(t *testing.T) {
	p := newInstallFixture(t)
	result, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
	if err != nil || result.Status != "host_control_installed" {
		t.Fatal(result, err)
	}
	path, _ := p.i.target("/usr/local/bin/aiql-agent-paper")
	raw, _ := os.ReadFile(path)
	if string(raw) != string(p.binary) || !strings.Contains(string(raw), "\r\n") {
		t.Fatal("ELF bytes changed")
	}
	for _, target := range installRetired {
		path, _ := p.i.target(target)
		if recoveryExists(path) {
			t.Fatal("retired entry remains", target)
		}
	}
	for _, name := range []string{"aiql-agent-paper-decision-premarket.timer", "aiql-agent-paper-decision-intraday.timer", "aiql-agent-paper-session.service", "aiql-daily-review.timer", "aiql-daily-review.service"} {
		path, _ := p.i.target("/etc/systemd/system/" + name)
		if recoveryExists(path) {
			t.Fatal("retired unit remains", name)
		}
	}
	// The retired 07:45 review timer is disabled before its file goes, so no
	// enable link is left behind in timers.target.wants.
	if calls := strings.Join(p.systemctlCalls("aiql-daily-review.timer"), ","); calls != "disable" {
		t.Fatalf("review timer calls: %q", calls)
	}
	if recoveryExists(p.i.pending) {
		t.Fatal("pending remains")
	}
	if p.states["aiql-watchdog.timer"]["ActiveState"] != "active" {
		t.Fatal(p.states)
	}
}
func TestInstallRejectsWrongArchitectureAndSelfCheckBeforeMutation(t *testing.T) {
	for _, wrong := range []string{"architecture", "self-check"} {
		t.Run(wrong, func(t *testing.T) {
			p := newInstallFixture(t)
			before := p.snapshot()
			if wrong == "architecture" {
				raw := fixtureControlELF()
				_, other := controlMachines()
				binary.LittleEndian.PutUint16(raw[18:20], other)
				p.write(filepath.Join(p.bundle, "aiql-agent-paper"), raw)
				p.manifest()
			} else {
				p.selfCheckBad = true
			}
			_, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
			if err == nil {
				t.Fatal("invalid binary accepted")
			}
			p.assertRestored(before)
			for _, c := range p.calls {
				if c.Name == "systemctl" {
					t.Fatal("invalid binary touched control plane")
				}
			}
		})
	}
}
func TestInstallBindsContentAddressedSourceRevisionBeforeMutation(t *testing.T) {
	for _, tc := range []struct{ name, revision, self, code string }{
		{"git-commit", strings.Repeat("a", 40), strings.Repeat("a", 40), "install_build_metadata_invalid"},
		{"uppercase", strings.Repeat("A", 64), strings.Repeat("A", 64), "install_build_metadata_invalid"},
		{"self-check-mismatch", strings.Repeat("a", 64), strings.Repeat("b", 64), "install_binary_self_check_failed"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			p := newInstallFixture(t)
			p.revision, p.selfRevision = tc.revision, tc.self
			p.manifest()
			before := p.snapshot()
			_, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
			recoveryWantCode(t, err, tc.code)
			p.assertRestored(before)
			for _, c := range p.calls {
				if c.Name == "systemctl" {
					t.Fatal("unbound source touched control plane")
				}
			}
		})
	}
}
func TestInstallRefusesActiveTradingBeforePausingOrReplacingFiles(t *testing.T) {
	p := newInstallFixture(t)
	before := p.snapshot()
	p.states["aiql-portfolio-paper-tick.timer"] = map[string]string{"UnitFileState": "enabled", "ActiveState": "active"}
	_, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
	recoveryWantCode(t, err, "install_requires_paused_paper")
	p.assertRestored(before)
	if p.states["aiql-portfolio-paper-tick.timer"]["ActiveState"] != "active" {
		t.Fatal("installer stopped active Paper")
	}
}
func TestInstallStageRetireAndReloadFailuresRestoreEveryOriginalAbsence(t *testing.T) {
	for _, failure := range []string{"stage", "target_write", "retire", "reload"} {
		t.Run(failure, func(t *testing.T) {
			p := newInstallFixture(t)
			before := p.snapshot()
			switch failure {
			case "target_write":
				write := p.i.writeFile
				failed := false
				target, _ := p.i.target("/usr/local/bin/aiql-watchdog")
				p.i.writeFile = func(path string, raw []byte, mode os.FileMode) error {
					if path == target && !failed {
						failed = true
						return fail("injected_target_write_failure")
					}
					return write(path, raw, mode)
				}
			case "stage":
				write := p.i.writeFile
				failed := false
				p.i.writeFile = func(path string, raw []byte, mode os.FileMode) error {
					if !failed && strings.HasPrefix(filepath.Base(path), "desired-") {
						failed = true
						return fail("injected_stage_failure")
					}
					return write(path, raw, mode)
				}
			case "retire":
				remove := p.i.removeFile
				target, _ := p.i.target(installRetired[0])
				failed := false
				p.i.removeFile = func(path string) error {
					if path == target && !failed {
						failed = true
						return errors.New("injected remove failure")
					}
					return remove(path)
				}
			case "reload":
				p.reloadFailure = true
			}
			result, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
			if err == nil || result.Status != "install_failed" {
				t.Fatal(result, err)
			}
			p.assertRestored(before)
			if p.states["aiql-watchdog.timer"]["UnitFileState"] != "enabled" || p.states["aiql-watchdog.timer"]["ActiveState"] != "inactive" {
				t.Fatal("infrastructure state not restored")
			}
		})
	}
}

// The first bundle that ships aiql-boot-secrets.service meets a host without
// the unit. Success enables it for the next boot only. A failure must drop that
// enablement while the unit file still exists: systemd refuses to disable a
// unit whose file is gone, and a rollback that stopped there would leave the
// paused timers, the directory permissions and the pending install behind.
func TestInstallFirstBootSecretsUnitIsEnabledOnceAndDisabledBeforeRemovalOnRollback(t *testing.T) {
	for _, failure := range []string{"none", "reload"} {
		t.Run(failure, func(t *testing.T) {
			p := newInstallFixture(t)
			target, _ := p.i.target("/etc/systemd/system/" + bootSecretsUnit)
			if err := os.Remove(target); err != nil {
				t.Fatal(err)
			}
			before := p.snapshot()
			p.reloadFailure = failure == "reload"
			result, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
			calls := strings.Join(p.systemctlCalls(bootSecretsUnit), ",")
			if failure == "none" {
				if err != nil || result.Status != "host_control_installed" || !recoveryExists(target) || calls != "enable" || p.states[bootSecretsUnit]["UnitFileState"] != "enabled" {
					t.Fatalf("result=%+v err=%v calls=%q state=%v", result, err, calls, p.states[bootSecretsUnit])
				}
				return
			}
			if err == nil || result.Status != "install_failed" {
				t.Fatal(result, err)
			}
			p.assertRestored(before)
			if recoveryExists(target) || calls != "disable,stop" {
				t.Fatalf("rollback must disable and stop the staged unit before removing it: exists=%v calls=%q", recoveryExists(target), calls)
			}
			if p.states["aiql-watchdog.timer"]["UnitFileState"] != "enabled" || p.states["aiql-watchdog.timer"]["ActiveState"] != "inactive" {
				t.Fatal("infrastructure state not restored after the boot unit rollback")
			}
		})
	}
}

// A bundle install enables and starts the infrastructure units it ships. When
// a later step fails, the units that did not exist before the install have been
// enabled and started by it: the watchdog timer here is absent before, and its
// start leaves it running yet reports a failure. The rollback must stop and disable them while their files still exist, remove the
// files, and leave nothing of the install behind.
func TestInstallRollbackStopsTheUnitsThisInstallStarted(t *testing.T) {
	p := newInstallFixture(t)
	watchdog, _ := p.i.target("/etc/systemd/system/aiql-watchdog.timer")
	if err := os.Remove(watchdog); err != nil {
		t.Fatal(err)
	}
	delete(p.states, "aiql-watchdog.timer")
	before := p.snapshot()
	p.startFailure = "aiql-watchdog.timer"
	result, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
	recoveryWantCode(t, err, "install_timer_restore_failed")
	if result.Status != "install_failed" || !result.OriginalRestored || result.RecoveryRequired {
		t.Fatalf("result=%+v", result)
	}
	p.assertRestored(before)
	calls := strings.Join(p.systemctlCalls("aiql-watchdog.timer"), ",")
	if calls != "enable,start,disable,stop" || recoveryExists(watchdog) {
		t.Fatalf("watchdog timer: calls=%q exists=%v", calls, recoveryExists(watchdog))
	}
	if state := p.states["aiql-watchdog.timer"]; state["UnitFileState"] != "disabled" || state["ActiveState"] != "inactive" {
		t.Fatalf("watchdog timer left %v after the rollback", state)
	}
	// Units that existed before the install (a paused trading timer among them)
	// are never disabled or stopped by the rollback.
	for _, unit := range []string{"aiql-watchdog.service", "aiql-portfolio-paper-tick.timer", "aiql-agent-paper-session.timer"} {
		if calls := p.systemctlCalls(unit); len(calls) != 0 {
			t.Fatalf("%s existed before the install and must not be touched: %v", unit, calls)
		}
	}
}

// When a unit this install started is still active after the rollback stopped
// it and removed its file (systemd returned success but the unit kept running),
// the restore pass fails closed: the pending install stays for an operator
// instead of a host that reports itself restored while a deleted unit runs.
func TestInstallRollbackFailsClosedWhenARemovedUnitIsStillActive(t *testing.T) {
	p := newInstallFixture(t)
	watchdog, _ := p.i.target("/etc/systemd/system/aiql-watchdog.timer")
	if err := os.Remove(watchdog); err != nil {
		t.Fatal(err)
	}
	delete(p.states, "aiql-watchdog.timer")
	p.startFailure = "aiql-watchdog.timer"
	p.stopIgnored = "aiql-watchdog.timer"
	result, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
	if err == nil || result.Status != "install_failed" || result.OriginalRestored || !result.RecoveryRequired {
		t.Fatalf("result=%+v err=%v", result, err)
	}
	if !recoveryExists(p.i.pending) {
		t.Fatal("a failed rollback must keep the pending install for an operator")
	}
	calls := strings.Join(p.systemctlCalls("aiql-watchdog.timer"), ",")
	if calls != "enable,start,disable,stop" || recoveryExists(watchdog) || p.states["aiql-watchdog.timer"]["ActiveState"] != "active" {
		t.Fatalf("calls=%q exists=%v state=%v", calls, recoveryExists(watchdog), p.states["aiql-watchdog.timer"])
	}
}

func TestInstallShellSyntaxFailureHasNoPauseOrFileMutation(t *testing.T) {
	p := newInstallFixture(t)
	before := p.snapshot()
	p.syntaxBad = true
	_, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
	recoveryWantCode(t, err, "install_shell_invalid")
	for _, c := range p.calls {
		if c.Name == "systemctl" {
			t.Fatal("syntax failure reached scheduler", c.Args)
		}
	}
	p.assertRestored(before)
}
func TestInstallProcessLossRecoversBeforeRetryAndRejectsForeignFiles(t *testing.T) {
	for _, foreign := range []bool{false, true} {
		t.Run(fmt.Sprint(foreign), func(t *testing.T) {
			p := newInstallFixture(t)
			p.crash = true
			func() {
				defer func() {
					if recover() == nil {
						t.Fatal("expected crash")
					}
				}()
				_, _ = p.i.InstallBundle(context.Background(), p.bundle, p.config)
			}()
			if !recoveryExists(p.i.pending) {
				t.Fatal("no durable recovery state")
			}
			if foreign {
				path, _ := p.i.target("/usr/local/bin/aiql-agent-paper")
				p.write(path, []byte("foreign executable\n"))
				_, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
				recoveryWantCode(t, err, "install_foreign_file_change")
				raw, _ := os.ReadFile(path)
				if string(raw) != "foreign executable\n" || !recoveryExists(p.i.pending) {
					t.Fatal("foreign file overwritten")
				}
			} else {
				result, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
				if err != nil || result.Status != "host_control_installed" || recoveryExists(p.i.pending) {
					t.Fatal(result, err)
				}
			}
		})
	}
}
func TestInstallCleanupCrashAfterCommitDoesNotRollbackVerifiedNewBinary(t *testing.T) {
	p := newInstallFixture(t)
	remove := p.i.removeFile
	failed := false
	p.i.removeFile = func(path string) error {
		if !failed && strings.HasPrefix(filepath.Base(path), "before-") {
			failed = true
			return errors.New("injected cleanup loss")
		}
		return remove(path)
	}
	_, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
	if err == nil || !recoveryExists(p.i.pending) {
		t.Fatal(err)
	}
	raw, _ := os.ReadFile(p.i.pending)
	var intent installIntent
	if json.Unmarshal(raw, &intent) != nil || intent.Phase != "committed" {
		t.Fatal("missing committed terminal")
	}
	result, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
	if err != nil || result.Status != "host_control_installed" || recoveryExists(p.i.pending) {
		t.Fatal(result, err)
	}
}

// The first bundle that ships aiql-host-broker.service meets a host whose Broker
// unit the installer never wrote. A rollback removes the shipped file like any
// unit this install introduced, but it must never disable or stop the Broker:
// only install-host-broker and heal own that lifecycle, and Status, Reconcile
// and a safety close need the Broker up through the rollback.
func TestInstallRollbackNeverStopsTheHostBroker(t *testing.T) {
	p := newInstallFixture(t)
	broker, _ := p.i.target("/etc/systemd/system/" + hostBrokerUnit)
	if recoveryExists(broker) {
		t.Fatal("fixture host already had the Broker unit")
	}
	p.startFailure = "aiql-watchdog.timer"
	result, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
	recoveryWantCode(t, err, "install_timer_restore_failed")
	if result.Status != "install_failed" || !result.OriginalRestored || result.RecoveryRequired {
		t.Fatalf("result=%+v", result)
	}
	if calls := p.systemctlCalls(hostBrokerUnit); len(calls) != 0 {
		t.Fatalf("the rollback touched the Host Broker: %v", calls)
	}
	if recoveryExists(broker) {
		t.Fatal("shipped Broker unit file survived the rollback")
	}
}
