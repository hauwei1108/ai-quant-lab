package papercontrol

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"sort"
	"strings"
	"time"
)

type Installer struct {
	cfg                  Config
	root, state, pending string
	deployment           *Deployment
	writeFile            func(string, []byte, os.FileMode) error
	removeFile           func(string) error
	pairedRequest        string
}
type InstallResult struct {
	Status               string `json:"status"`
	SourceRevision       string `json:"source_revision,omitempty"`
	BinarySHA256         string `json:"binary_sha256,omitempty"`
	UnitsInstalled       int    `json:"units_installed"`
	RetiredRemoved       int    `json:"retired_removed"`
	TransactionAuthority bool   `json:"transaction_authority"`
	LiveEffect           string `json:"live_effect"`
	OriginalRestored     bool   `json:"original_restored"`
	RecoveryRequired     bool   `json:"recovery_required"`
}
type installFile struct {
	Present bool   `json:"present"`
	SHA     string `json:"sha256,omitempty"`
	Mode    uint32 `json:"mode,omitempty"`
	Stored  string `json:"stored,omitempty"`
	UID     int    `json:"uid"`
	GID     int    `json:"gid"`
}
type installIntent struct {
	Version          int                          `json:"host_install_schema_version"`
	Scope            string                       `json:"scope"`
	Directory        string                       `json:"directory"`
	Before           map[string]installFile       `json:"before"`
	Desired          map[string]installFile       `json:"desired"`
	Timers           map[string]map[string]string `json:"timers"`
	Phase            string                       `json:"phase"`
	BeforeDirectory  installDirectoryPermissions  `json:"before_directory"`
	DesiredDirectory installDirectoryPermissions  `json:"desired_directory"`
	PairedRequest    string                       `json:"paired_request_sha256,omitempty"`
}

// installBuild.SourceRevision is the SHA-256 content address of the Go build
// inputs (never a git commit), so docs-only commits keep one bundle SHA.
type installBuild struct {
	Version        int               `json:"host_control_build_schema_version"`
	Target         string            `json:"target"`
	SourceRevision string            `json:"source_revision"`
	BinarySHA      string            `json:"binary_sha256"`
	Files          map[string]string `json:"files"`
}

// bootSecretsUnit refreshes the tmpfs secrets before docker and the Host Broker
// start after a reboot. It is enabled (never started) by the bundle install so
// it only ever runs at boot, and disabled again when a rollback removes it.
const bootSecretsUnit = "aiql-boot-secrets.service"

var installBundleSources = map[string]string{"aiql-agent-paper": "/usr/local/bin/aiql-agent-paper", "market_input_diagnostics.py": "/usr/local/bin/market_input_diagnostics.py", "paper_candidate.py": "/usr/local/bin/paper_candidate.py", "historical_market.py": "/usr/local/bin/historical_market.py", "paper_signal_evidence.py": "/usr/local/bin/paper_signal_evidence.py", "aiql-watchdog": "/usr/local/bin/aiql-watchdog", "aiql-agent-deploy": "/usr/local/bin/aiql-agent-deploy", "aiql-watchdog.service": "/etc/systemd/system/aiql-watchdog.service", "aiql-watchdog.timer": "/etc/systemd/system/aiql-watchdog.timer", bootSecretsUnit: "/etc/systemd/system/" + bootSecretsUnit, hostBrokerUnit: "/etc/systemd/system/" + hostBrokerUnit, botMarketUnit: "/etc/systemd/system/" + botMarketUnit, botDataService: "/etc/systemd/system/" + botDataService, botDataTimer: "/etc/systemd/system/" + botDataTimer, lineNotifyService: "/etc/systemd/system/" + lineNotifyService, lineNotifyTimer: "/etc/systemd/system/" + lineNotifyTimer, "paper-day-plan-4.0.0.yaml": InstalledDailyPlan, "host-control-build.json": "/usr/local/lib/aiql/paper-control/host-control-build.json"}
var installRetired = []string{"/usr/local/bin/aiql-host", "/usr/local/bin/aiql-paper-tools", "/usr/local/bin/portfolio_recovery.py", "/usr/local/bin/portfolio_repair.py", "/usr/local/bin/paper_switch.py", "/usr/local/bin/daily_release.py", "/usr/local/bin/aiql-agent-paper-service", "/etc/aiql/agent-paper.env", "/usr/local/bin/aiql-agent-paper-log-uploader", "/var/lib/aiql-host/agent-paper-log-version", "/usr/local/lib/aiql/paper-control/paper-day-plan-3.0.0.yaml"}
var installRetiredPortfolio = []string{"day-open", "day-risk", "day-close", "day-finalize", "night-open", "night-risk", "night-close", "night-finalize"}

func NewInstaller(cfg Config) (*Installer, error) {
	if cfg.Root == "" {
		cfg.Root = "/srv/aiql"
	}
	if cfg.StateDir == "" {
		cfg.StateDir = "/var/lib/aiql-host"
	}
	if cfg.Runner == nil || cfg.Locks == nil {
		return nil, fail("install_configuration_invalid")
	}
	root := cfg.Configuration["install_root"]
	if root == "" {
		root = "/"
	}
	absolute, err := filepath.Abs(root)
	if err != nil {
		return nil, fail("install_root_invalid")
	}
	if cfg.Configuration == nil {
		cfg.Configuration = map[string]string{}
	}
	configuration := map[string]string{}
	for k, v := range cfg.Configuration {
		configuration[k] = v
	}
	cfg.Configuration = configuration
	if cfg.Configuration["systemd_dir"] == "" {
		cfg.Configuration["systemd_dir"] = filepath.Join(absolute, filepath.FromSlash("etc/systemd/system"))
	}
	d, err := NewDeployment(cfg)
	if err != nil {
		return nil, err
	}
	return &Installer{cfg: d.cfg, root: absolute, state: cfg.StateDir, pending: filepath.Join(cfg.StateDir, "host-control-install.pending.json"), deployment: d, writeFile: installAtomic, removeFile: os.Remove}, nil
}
func (i *Installer) target(path string) (string, error) {
	if !strings.HasPrefix(path, "/") || strings.Contains(path, "\\") || strings.Contains(path, "/../") || strings.Contains(path, "/./") {
		return "", fail("install_target_invalid")
	}
	resolved := filepath.Join(i.root, filepath.FromSlash(strings.TrimPrefix(path, "/")))
	rel, err := filepath.Rel(i.root, resolved)
	if err != nil || strings.HasPrefix(rel, "..") {
		return "", fail("install_target_invalid")
	}
	return resolved, nil
}

// controlELFArch is the Go architecture of a 64-bit little-endian Linux ELF
// executable a Paper host may run: amd64 (machine 62) or arm64 (machine 183).
func controlELFArch(raw []byte) (string, error) {
	if len(raw) < 64 || !bytes.Equal(raw[:4], []byte{0x7f, 'E', 'L', 'F'}) || raw[4] != 2 || raw[5] != 1 || raw[6] != 1 || !recoveryHas([]string{"2", "3"}, fmt.Sprint(binary.LittleEndian.Uint16(raw[16:18]))) {
		return "", fail("install_binary_platform_invalid")
	}
	switch binary.LittleEndian.Uint16(raw[18:20]) {
	case 62:
		return "amd64", nil
	case 183:
		return "arm64", nil
	}
	return "", fail("install_binary_platform_invalid")
}

// ValidateControlELF accepts only an executable for this host's own
// architecture: the installer is the bundle's binary running on the host.
func ValidateControlELF(raw []byte) error {
	arch, err := controlELFArch(raw)
	if err != nil {
		return err
	}
	if arch != runtime.GOARCH {
		return fail("install_binary_platform_invalid")
	}
	return nil
}
func (i *Installer) InstallBundle(ctx context.Context, bundleRoot, configSource string) (InstallResult, error) {
	files, units, build, err := i.bundleReplacementFiles(ctx, bundleRoot, configSource)
	if err != nil {
		return InstallResult{}, err
	}
	result, err := i.install(ctx, "bundle", files, units)
	result.SourceRevision, result.BinarySHA256 = build.SourceRevision, build.BinarySHA
	return result, err
}
func (i *Installer) bundleReplacementFiles(ctx context.Context, bundleRoot, configSource string) (map[string]UnitReplacement, map[string]UnitReplacement, installBuild, error) {
	files, build, err := i.bundleFiles(ctx, bundleRoot, configSource)
	if err != nil {
		return nil, nil, build, err
	}
	daily := files[InstalledDailyPlan].Content
	units, err := RenderUnits(daily)
	if err != nil {
		return nil, nil, build, err
	}
	for name, value := range units {
		files["/etc/systemd/system/"+name] = value
	}
	for _, path := range installRetired {
		files[path] = UnitReplacement{Remove: true}
	}
	for _, phase := range installRetiredPortfolio {
		for _, suffix := range []string{".timer", ".service"} {
			files["/etc/systemd/system/aiql-portfolio-paper-"+phase+suffix] = UnitReplacement{Remove: true}
		}
	}
	return files, units, build, nil
}
func (i *Installer) filesMatch(files map[string]UnitReplacement) bool {
	for path, value := range files {
		target, err := i.target(path)
		if err != nil {
			return false
		}
		current, _, err := installReadFile(target)
		want := installFile{Present: !value.Remove, SHA: recoveryHash(value.Content), Mode: uint32(installEffectiveMode(value.Mode)), UID: os.Getuid(), GID: os.Getgid()}
		if err != nil || !installSame(current, want) {
			return false
		}
	}
	return true
}
func (i *Installer) InstallUnits(ctx context.Context, dailyRaw []byte) (InstallResult, error) {
	units, err := RenderUnits(dailyRaw)
	if err != nil {
		return InstallResult{}, err
	}
	files := map[string]UnitReplacement{}
	for name, value := range units {
		files["/etc/systemd/system/"+name] = value
	}
	for _, phase := range installRetiredPortfolio {
		for _, suffix := range []string{".timer", ".service"} {
			files["/etc/systemd/system/aiql-portfolio-paper-"+phase+suffix] = UnitReplacement{Remove: true}
		}
	}
	return i.install(ctx, "units", files, units)
}
func (i *Installer) bundleFiles(ctx context.Context, root, configSource string) (map[string]UnitReplacement, installBuild, error) {
	var build installBuild
	raw, err := deploymentRead(filepath.Join(root, "host-control-build.json"), 64*1024)
	if err != nil {
		return nil, build, err
	}
	if json.Unmarshal(raw, &build) != nil || build.Version != 1 || build.Target != "linux/"+runtime.GOARCH || !recoverySHA.MatchString(build.SourceRevision) || !recoverySHA.MatchString(build.BinarySHA) {
		return nil, build, fail("install_build_metadata_invalid")
	}
	binaryPath := filepath.Join(root, "aiql-agent-paper")
	executable, err := deploymentRead(binaryPath, 64*1024*1024)
	if err != nil {
		return nil, build, err
	}
	if err = ValidateControlELF(executable); err != nil {
		return nil, build, err
	}
	if recoveryHash(executable) != build.BinarySHA {
		return nil, build, fail("install_binary_digest_mismatch")
	}
	result, err := i.cfg.Runner.Run(ctx, Command{Name: binaryPath, Args: []string{"self-check"}, Timeout: 5 * time.Second})
	if err != nil || result.ExitCode != 0 {
		return nil, build, fail("install_binary_self_check_failed")
	}
	value, err := recoveryJSON(bytes.TrimSpace(result.Stdout))
	if err != nil || value["status"] != "ok" || value["os"] != "linux" || value["arch"] != runtime.GOARCH || value["source_revision"] != build.SourceRevision || value["transaction_authority"] != false || value["live_effect"] != "none" {
		return nil, build, fail("install_binary_self_check_failed")
	}
	files := map[string]UnitReplacement{}
	for name, target := range installBundleSources {
		content, err := deploymentRead(filepath.Join(root, name), 64*1024*1024)
		if err != nil {
			return nil, build, err
		}
		if name != "host-control-build.json" {
			if build.Files[name] != recoveryHash(content) {
				return nil, build, fail("install_bundle_source_changed")
			}
		}
		mode := os.FileMode(0755)
		if strings.HasSuffix(name, ".service") || strings.HasSuffix(name, ".timer") || strings.HasSuffix(name, ".yaml") || name == "host-control-build.json" {
			mode = 0644
		}
		files[target] = UnitReplacement{Content: content, Mode: mode}
	}
	expected := len(installBundleSources) - 1
	if len(build.Files) != expected {
		return nil, build, fail("install_bundle_source_scope_invalid")
	}
	for _, name := range []string{"aiql-watchdog", "aiql-agent-deploy"} {
		if out, err := i.cfg.Runner.Run(ctx, Command{Name: "bash", Args: []string{"-n", filepath.Join(root, name)}, Timeout: 5 * time.Second}); err != nil || out.ExitCode != 0 {
			return nil, build, fail("install_shell_invalid")
		}
	}
	for _, name := range []string{"market_input_diagnostics.py", "paper_candidate.py", "historical_market.py", "paper_signal_evidence.py"} {
		out, err := i.cfg.Runner.Run(ctx, Command{Name: "python3", Args: []string{"-B", "-c", "import ast,pathlib,sys; ast.parse(pathlib.Path(sys.argv[1]).read_text())", filepath.Join(root, name)}, Timeout: 5 * time.Second})
		if err != nil || out.ExitCode != 0 {
			return nil, build, fail("install_python_capability_invalid")
		}
	}
	configuration, err := deploymentRead(configSource, 16*1024)
	if err != nil || !validInstallConfiguration(configuration) {
		return nil, build, fail("install_configuration_invalid")
	}
	files["/etc/aiql/host-control.conf"] = UnitReplacement{Content: configuration, Mode: 0600}
	return files, build, nil
}
func validInstallConfiguration(raw []byte) bool {
	required := map[string]bool{"PROJECT_NAME": false, "CONTROL_BUNDLE_SHA256": false, "SECRETS_DIR": false}
	for _, line := range strings.Split(strings.TrimSpace(string(raw)), "\n") {
		line = strings.TrimSuffix(line, "\r")
		key, value, ok := strings.Cut(line, "=")
		known, exists := required[key]
		if !ok || !exists || known || len(value) < 3 || value[0] != '\'' || value[len(value)-1] != '\'' {
			return false
		}
		value = value[1 : len(value)-1]
		if value == "" || strings.Trim(value, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_./:@-") != "" {
			return false
		}
		if key == "CONTROL_BUNDLE_SHA256" && !recoverySHA.MatchString(value) {
			return false
		}
		required[key] = true
	}
	for _, found := range required {
		if !found {
			return false
		}
	}
	return true
}
func (i *Installer) install(ctx context.Context, scope string, files map[string]UnitReplacement, units map[string]UnitReplacement) (InstallResult, error) {
	result := InstallResult{Status: "install_failed", TransactionAuthority: false, LiveEffect: "none"}
	if recoveryExists(i.deployment.pendingPath) {
		owner, ok := i.cfg.Locks.(interface{ Owned(string) bool })
		if !ok || !owner.Owned(filepath.Join(i.state, "control.lock")) {
			return result, fail("install_existing_operation_requires_inherited_lock")
		}
	}
	lock, err := i.cfg.Locks.Lock(ctx, filepath.Join(i.state, "install-control.lock"), 0)
	if err != nil {
		return result, fail("install_busy")
	}
	defer lock()
	control, err := i.cfg.Locks.Lock(ctx, filepath.Join(i.state, "control.lock"), 0)
	if err != nil {
		return result, fail("install_control_busy")
	}
	defer control()
	if !recoveryExists(i.pending) && !recoveryExists(i.deployment.pendingPath) {
		if i.filesMatch(files) {
			result.Status = "paper_units_unchanged"
			if scope == "bundle" {
				result.Status = "host_control_unchanged"
			}
			return result, nil
		}
	}
	if err = i.requirePaused(ctx); err != nil {
		return result, err
	}
	if err = i.recover(ctx); err != nil {
		return result, err
	}
	if err = i.requirePaused(ctx); err != nil {
		return result, err
	}
	if pending, err := i.deployment.pending(); err != nil {
		return result, err
	} else if pending != nil {
		bounded := map[string]UnitReplacement{}
		for name, value := range units {
			if recoveryHas(deploymentUnitFiles(), name) {
				bounded[name] = value
			}
		}
		if err = i.deployment.StageUnitReplacement(bounded); err != nil {
			return result, err
		}
	}
	timers, err := i.infrastructureTimers(ctx)
	if err != nil {
		return result, err
	}
	intent, err := i.stage(scope, files, timers)
	if err != nil {
		return result, err
	}
	intent.PairedRequest = i.pairedRequest
	if err = i.save(intent); err != nil {
		_ = i.cleanup(intent)
		return result, err
	}
	if err = i.apply(ctx, intent); err != nil {
		restoreCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 30*time.Second)
		defer cancel()
		rollbackErr := i.rollback(restoreCtx, intent)
		result.OriginalRestored = rollbackErr == nil
		result.RecoveryRequired = rollbackErr != nil
		return result, &Failure{Code: deploymentCode(err), Details: map[string]any{"original_restored": result.OriginalRestored, "recovery_required": result.RecoveryRequired}}
	}
	if err = i.finishTimers(ctx, intent, true); err != nil {
		restoreCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 30*time.Second)
		defer cancel()
		rollbackErr := i.rollback(restoreCtx, intent)
		result.OriginalRestored = rollbackErr == nil
		result.RecoveryRequired = rollbackErr != nil
		return result, &Failure{Code: deploymentCode(err), Details: map[string]any{"original_restored": result.OriginalRestored, "recovery_required": result.RecoveryRequired}}
	}
	intent.Phase = "committed"
	if err = i.save(intent); err != nil {
		return result, err
	}
	if intent.PairedRequest == "" && intent.Scope == "bundle" {
		i.startLineNotify(ctx)
	}
	for _, value := range files {
		if value.Remove {
			result.RetiredRemoved++
		}
	}
	for name, value := range units {
		if !value.Remove && strings.HasSuffix(name, ".service") {
			result.UnitsInstalled++
		}
	}
	if intent.PairedRequest == "" {
		if err = i.clear(intent); err != nil {
			return result, err
		}
	}
	result.Status = "host_control_installed"
	if scope == "units" {
		result.Status = "paper_units_installed"
	}
	return result, nil
}

// startLineNotify turns on the LINE check (line_notify.go) once a bundle
// install is final. A plain install is final at its commit, above. A paired
// upgrade is final only when the whole upgrade has finished on its normal path
// (Deployment.Upgrade, after clearPending): until then its migration can still
// fail and roll the install back, so a rollback never finds the check running
// and never has an enable to undo; it removes the units like any other unit
// that did not exist before the install.
//
// The paths that finish an upgrade after an interruption (cleanupCommitted,
// RecoverUpgrade) change no scheduler at all, the Owner's later pause
// included, so they do not start the check either. The next bundle does, or
// the Owner enabling the timer by hand (docs/operations/paper-host.md).
//
// Every install that changes the bundle enables and restarts the timer, so a
// start that was refused once is made up by the next release. That also turns
// a timer the Owner disabled back on: the lasting way to stop the pushes is to
// remove the token file (docs/operations/paper-host.md).
//
// The check carries no trading duty, so this is best effort: a host that
// cannot enable or start it is installed all the same, `status` shows the
// unit, and nothing here can fail or roll back the install.
func (i *Installer) startLineNotify(ctx context.Context) {
	if path, err := i.target("/etc/systemd/system/" + lineNotifyTimer); err != nil || !installRegular(path) {
		return
	}
	for _, verb := range []string{"enable", "restart"} {
		_, _ = hostRun(ctx, i.cfg, "install_line_notify_unavailable", 30*time.Second, "systemctl", verb, lineNotifyTimer)
	}
}

// installRegular reports whether path is a regular file, not a link to one.
func installRegular(path string) bool {
	info, err := os.Lstat(path)
	return err == nil && info.Mode().IsRegular()
}

// paperIdleUnits are the Paper timers and services that are all inactive, with
// no queued job, when Paper is paused and idle.
func paperIdleUnits() (timers, services []string) {
	timers = recoveryAllTimers()
	services = append(append([]string{}, recoveryServices...), "aiql-agent-paper-regime-shadow.service")
	for _, phase := range installRetiredPortfolio {
		timers = append(timers, "aiql-portfolio-paper-"+phase+".timer")
		services = append(services, "aiql-portfolio-paper-"+phase+".service")
	}
	return timers, services
}

func (i *Installer) requirePaused(ctx context.Context) error {
	names, services := paperIdleUnits()
	states, err := i.units(ctx, names)
	if err != nil {
		return err
	}
	for _, value := range states {
		state, err := deploymentTimerState(value)
		if err != nil || state["ActiveState"] != "inactive" {
			return fail("install_requires_paused_paper")
		}
	}
	observed, err := i.units(ctx, services)
	if err != nil {
		return err
	}
	for _, unit := range observed {
		if !recoveryHas([]string{"inactive", "failed"}, unit["ActiveState"]) || (unit["Job"] != "" && unit["Job"] != "0") {
			return fail("install_requires_idle_paper")
		}
	}
	return nil
}
func (i *Installer) infrastructureTimers(ctx context.Context) (map[string]map[string]string, error) {
	states, err := i.units(ctx, []string{"aiql-watchdog.timer"})
	if err != nil {
		return nil, err
	}
	out := map[string]map[string]string{}
	for name, value := range states {
		state, err := installInfrastructureState(value)
		if err != nil {
			return nil, err
		}
		out[name] = map[string]string{"UnitFileState": recoveryString(state, "UnitFileState"), "ActiveState": recoveryString(state, "ActiveState")}
	}
	return out, nil
}
func (i *Installer) stage(scope string, files map[string]UnitReplacement, timers map[string]map[string]string) (installIntent, error) {
	var nonce [16]byte
	if _, err := rand.Read(nonce[:]); err != nil {
		return installIntent{}, fail("install_stage_failed")
	}
	directory := "control-install-" + hex.EncodeToString(nonce[:])
	root := filepath.Join(i.state, directory)
	if err := os.MkdirAll(root, 0700); err != nil {
		return installIntent{}, fail("install_stage_failed")
	}
	intent := installIntent{Version: 1, Scope: scope, Directory: directory, Before: map[string]installFile{}, Desired: map[string]installFile{}, Timers: timers, Phase: "prepared"}
	beforeDirectory, err := installDirectoryState(i.state)
	if err != nil {
		_ = i.cleanup(intent)
		return intent, err
	}
	intent.BeforeDirectory = beforeDirectory
	intent.DesiredDirectory, err = i.desiredDirectoryState(beforeDirectory)
	if err != nil {
		_ = i.cleanup(intent)
		return intent, err
	}
	index := 0
	for _, path := range installSorted(files) {
		target, err := i.target(path)
		if err != nil {
			_ = i.cleanup(intent)
			return intent, err
		}
		before, raw, err := installReadFile(target)
		if err != nil {
			_ = i.cleanup(intent)
			return intent, err
		}
		if i.root == "/" && before.Present && before.UID != 0 {
			_ = i.cleanup(intent)
			return intent, fail("install_target_owner_invalid")
		}
		if before.Present {
			before.Stored = fmt.Sprintf("before-%03d", index)
			intent.Before[path] = before
			if err = i.writeFile(filepath.Join(root, before.Stored), raw, 0600); err != nil {
				_ = i.cleanup(intent)
				return intent, err
			}
		}
		intent.Before[path] = before
		change := files[path]
		desired := installFile{}
		if !change.Remove {
			desired = installFile{Present: true, SHA: recoveryHash(change.Content), Mode: uint32(installEffectiveMode(change.Mode)), Stored: fmt.Sprintf("desired-%03d", index), UID: os.Getuid(), GID: os.Getgid()}
			intent.Desired[path] = desired
			if err = i.writeFile(filepath.Join(root, desired.Stored), change.Content, 0600); err != nil {
				_ = i.cleanup(intent)
				return intent, err
			}
		}
		intent.Desired[path] = desired
		index++
	}
	return intent, nil
}
func installSorted[T any](items map[string]T) []string {
	names := make([]string, 0, len(items))
	for name := range items {
		names = append(names, name)
	}
	sort.Strings(names)
	return names
}
func installEffectiveMode(mode os.FileMode) os.FileMode {
	if runtime.GOOS == "windows" {
		if mode&0200 != 0 {
			return 0666
		}
		return 0444
	}
	return mode.Perm()
}
func installReadFile(path string) (installFile, []byte, error) {
	info, err := os.Lstat(path)
	if errors.Is(err, os.ErrNotExist) {
		return installFile{}, nil, nil
	}
	if err != nil || !info.Mode().IsRegular() {
		return installFile{}, nil, fail("install_target_not_regular")
	}
	raw, err := deploymentRead(path, 64*1024*1024)
	if err != nil {
		return installFile{}, nil, err
	}
	uid, gid := installOwnership(info)
	return installFile{Present: true, SHA: recoveryHash(raw), Mode: uint32(info.Mode().Perm()), UID: uid, GID: gid}, raw, nil
}
func installSame(a, b installFile) bool {
	return a.Present == b.Present && (!a.Present || (a.SHA == b.SHA && a.Mode == b.Mode && a.UID == b.UID && a.GID == b.GID))
}
func installAtomic(path string, raw []byte, mode os.FileMode) error {
	for parent := filepath.Dir(path); ; parent = filepath.Dir(parent) {
		info, err := os.Lstat(parent)
		if err == nil && info.Mode()&os.ModeSymlink != 0 {
			return fail("install_target_parent_link")
		}
		if err != nil && !errors.Is(err, os.ErrNotExist) {
			return fail("install_target_parent_invalid")
		}
		if parent == filepath.Dir(parent) {
			break
		}
	}
	if info, err := os.Lstat(path); err == nil && !info.Mode().IsRegular() {
		return fail("install_target_not_regular")
	}
	if err := os.MkdirAll(filepath.Dir(path), 0755); err != nil {
		return fail("install_write_failed")
	}
	f, err := os.CreateTemp(filepath.Dir(path), ".aiql-install-")
	if err != nil {
		return fail("install_write_failed")
	}
	temporary := f.Name()
	defer os.Remove(temporary)
	_, err = f.Write(raw)
	if err == nil {
		err = f.Sync()
	}
	if err == nil {
		err = f.Chmod(mode)
	}
	if runtime.GOOS != "windows" && os.Geteuid() == 0 && err == nil {
		err = f.Chown(0, 0)
	}
	closeErr := f.Close()
	if err == nil {
		err = closeErr
	}
	if err != nil {
		return fail("install_write_failed")
	}
	if runtime.GOOS == "windows" && recoveryExists(path) {
		_ = os.Chmod(path, 0600)
	}
	if err = os.Rename(temporary, path); err != nil {
		return fail("install_write_failed")
	}
	if runtime.GOOS != "windows" {
		dir, err := os.Open(filepath.Dir(path))
		if err != nil {
			return fail("install_directory_sync_failed")
		}
		err = dir.Sync()
		_ = dir.Close()
		if err != nil {
			return fail("install_directory_sync_failed")
		}
	}
	return nil
}
func (i *Installer) save(intent installIntent) error {
	return i.writeFile(i.pending, recoveryCanonical(intent), 0600)
}
func (i *Installer) apply(ctx context.Context, intent installIntent) error {
	if err := i.verifyDirectoryOwner(intent); err != nil {
		return err
	}
	if err := i.setDirectoryState(intent.DesiredDirectory); err != nil {
		return err
	}
	for _, name := range retiredRecoveryUnits {
		states, err := i.units(ctx, []string{name})
		if err != nil {
			return err
		}
		if states[name]["LoadState"] == "not-found" {
			continue
		}
		args := []string{"systemctl", "stop", name}
		if strings.HasSuffix(name, ".timer") || strings.HasSuffix(name, ".path") {
			args = []string{"systemctl", "disable", "--now", name}
		}
		if _, err = i.deployment.call(ctx, args, nil, "install_retired_schedule_stop_failed", false); err != nil {
			return err
		}
	}
	if intent.Timers["aiql-watchdog.timer"]["ActiveState"] == "active" {
		if _, err := i.deployment.call(ctx, []string{"systemctl", "stop", "aiql-watchdog.timer"}, nil, "install_timer_pause_failed", false); err != nil {
			return err
		}
	}
	states, err := i.units(ctx, []string{"aiql-watchdog.service"})
	unit := states["aiql-watchdog.service"]
	if err != nil || !recoveryHas([]string{"inactive", "failed"}, unit["ActiveState"]) || (unit["Job"] != "" && unit["Job"] != "0") {
		return fail("install_infrastructure_service_running")
	}
	for _, path := range installSorted(intent.Desired) {
		target, _ := i.target(path)
		current, _, err := installReadFile(target)
		if err != nil {
			return err
		}
		if !installSame(current, intent.Before[path]) {
			return fail("install_foreign_file_change")
		}
		desired := intent.Desired[path]
		if desired.Present {
			raw, err := i.stored(intent, desired)
			if err != nil {
				return err
			}
			if err = i.writeFile(target, raw, os.FileMode(desired.Mode)); err != nil {
				return err
			}
			if err = installRestoreOwnership(target, desired); err != nil {
				return err
			}
		} else if current.Present {
			if err = i.removeFile(target); err != nil {
				return fail("install_retire_failed")
			}
		}
	}
	if _, err := i.deployment.call(ctx, []string{"systemctl", "daemon-reload"}, nil, "install_reload_failed", false); err != nil {
		return err
	}
	for path, want := range intent.Desired {
		target, _ := i.target(path)
		actual, _, err := installReadFile(target)
		if err != nil || !installSame(actual, want) {
			return fail("install_file_terminal_mismatch")
		}
	}
	if desired, ok := intent.Desired["/etc/systemd/system/"+bootSecretsUnit]; ok && desired.Present {
		// Enabled for the next boot only; starting it now would re-fetch secrets
		// under an install that may still be rolled back.
		if _, err := i.deployment.call(ctx, []string{"systemctl", "enable", bootSecretsUnit}, nil, "install_boot_unit_enable_failed", false); err != nil {
			return err
		}
	}
	return nil
}
func (i *Installer) stored(intent installIntent, item installFile) ([]byte, error) {
	if !item.Present || !strings.HasPrefix(item.Stored, "before-") && !strings.HasPrefix(item.Stored, "desired-") || filepath.Base(item.Stored) != item.Stored {
		return nil, fail("install_backup_invalid")
	}
	raw, err := deploymentRead(filepath.Join(i.state, intent.Directory, item.Stored), 64*1024*1024)
	if err != nil || recoveryHash(raw) != item.SHA {
		return nil, fail("install_backup_changed")
	}
	return raw, nil
}
func (i *Installer) finishTimers(ctx context.Context, intent installIntent, success bool) error {
	for _, name := range []string{"aiql-watchdog.timer"} {
		state := intent.Timers[name]
		if len(state) != 2 {
			return fail("install_saved_timer_invalid")
		}
		enabled, active := state["UnitFileState"] == "enabled", state["ActiveState"] == "active"
		if success && intent.Scope == "bundle" && name == "aiql-watchdog.timer" {
			enabled, active = true, true
		}
		if !success {
			// A unit that did not exist before this install has just been removed by
			// the rollback, which disabled and stopped it while the file still
			// existed. systemd refuses to enable, disable or start a unit whose file
			// is gone, so the restore is verified instead of repeated: a unit still
			// running from the deleted file is a failed rollback that keeps the
			// pending install for an operator, never a restored host.
			if before, tracked := intent.Before["/etc/systemd/system/"+name]; tracked && !before.Present {
				if target, _ := i.target("/etc/systemd/system/" + name); !recoveryExists(target) {
					states, err := i.units(ctx, []string{name})
					if err != nil {
						return err
					}
					if active := states[name]["ActiveState"]; active != "inactive" && active != "failed" {
						return fail("install_timer_restore_failed")
					}
					continue
				}
			}
		}
		enable, start := "disable", "stop"
		if enabled {
			enable = "enable"
		}
		if active {
			start = "start"
		}
		if _, err := i.deployment.call(ctx, []string{"systemctl", enable, name}, nil, "install_timer_restore_failed", false); err != nil {
			return err
		}
		if _, err := i.deployment.call(ctx, []string{"systemctl", start, name}, nil, "install_timer_restore_failed", false); err != nil {
			return err
		}
		states, err := i.units(ctx, []string{name})
		unit := states[name]
		if err != nil {
			return err
		}
		actual, err := installInfrastructureState(unit)
		want := recoveryObject{"UnitFileState": "disabled", "ActiveState": "inactive"}
		if enabled {
			want["UnitFileState"] = "enabled"
		}
		if active {
			want["ActiveState"] = "active"
		}
		if err != nil || !recoveryEqual(actual, want) {
			return fail("install_timer_terminal_mismatch")
		}
	}
	return nil
}
func (i *Installer) rollback(ctx context.Context, intent installIntent) error {
	if err := i.verifyDirectoryOwner(intent); err != nil {
		return err
	}
	for _, path := range installSorted(intent.Before) {
		target, err := i.target(path)
		if err != nil {
			return err
		}
		current, _, err := installReadFile(target)
		if err != nil {
			return err
		}
		if !installSame(current, intent.Before[path]) && !installSame(current, intent.Desired[path]) {
			return fail("install_foreign_file_change")
		}
	}
	// Units that did not exist before this install are removed by the loop
	// below. systemd refuses to enable, disable or start a unit whose file is
	// gone, so any enablement or activity they gained (apply starts the
	// infrastructure units on success, and a later known failure still rolls
	// back) is undone while the staged files still exist. The Host Broker unit
	// is the exception: the bundle ships its definition, but only
	// install-host-broker and the watchdog's heal start or stop the Broker,
	// and Status, Reconcile and a safety close need it up through a rollback.
	for _, path := range installSorted(intent.Before) {
		if before := intent.Before[path]; before.Present || !strings.HasPrefix(path, "/etc/systemd/system/") || filepath.Base(path) == hostBrokerUnit {
			continue
		}
		if target, _ := i.target(path); recoveryExists(target) {
			for _, verb := range []string{"disable", "stop"} {
				if _, err := i.deployment.call(ctx, []string{"systemctl", verb, filepath.Base(path)}, nil, "install_rollback_unit_disable_failed", false); err != nil {
					return err
				}
			}
		}
	}
	for _, path := range installSorted(intent.Before) {
		target, _ := i.target(path)
		before := intent.Before[path]
		current, _, _ := installReadFile(target)
		if installSame(current, before) {
			continue
		}
		if before.Present {
			raw, err := i.stored(intent, before)
			if err != nil {
				return err
			}
			if err = i.writeFile(target, raw, os.FileMode(before.Mode)); err != nil {
				return err
			}
			if err = installRestoreOwnership(target, before); err != nil {
				return err
			}
		} else if err := i.removeFile(target); err != nil && !errors.Is(err, os.ErrNotExist) {
			return fail("install_rollback_failed")
		}
	}
	if _, err := i.deployment.call(ctx, []string{"systemctl", "daemon-reload"}, nil, "install_rollback_reload_failed", false); err != nil {
		return err
	}
	if err := i.finishTimers(ctx, intent, false); err != nil {
		return err
	}
	if err := i.setDirectoryState(intent.BeforeDirectory); err != nil {
		return err
	}
	intent.Phase = "rolled_back"
	if err := i.save(intent); err != nil {
		return err
	}
	return i.clear(intent)
}
func (i *Installer) recover(ctx context.Context) error {
	if !recoveryExists(i.pending) {
		return nil
	}
	raw, err := deploymentRead(i.pending, 256*1024)
	if err != nil {
		return err
	}
	var intent installIntent
	if json.Unmarshal(raw, &intent) != nil || intent.Version != 1 || !recoveryHas([]string{"bundle", "units"}, intent.Scope) || !validInstallDirectory(intent.Directory) || len(intent.Before) == 0 || len(intent.Before) != len(intent.Desired) {
		return fail("install_recovery_marker_invalid")
	}
	if intent.PairedRequest != "" {
		return fail("install_paired_operation_pending")
	}
	allowed := i.allowedTargets()
	for path := range intent.Before {
		if !allowed[path] {
			return fail("install_recovery_target_invalid")
		}
		if _, ok := intent.Desired[path]; !ok {
			return fail("install_recovery_marker_invalid")
		}
	}
	if intent.Phase == "committed" || intent.Phase == "rolled_back" {
		directory, err := installDirectoryState(i.state)
		wantDirectory := intent.DesiredDirectory
		if intent.Phase == "rolled_back" {
			wantDirectory = intent.BeforeDirectory
		}
		if err != nil || directory != wantDirectory {
			return fail("install_state_permissions_changed")
		}
		expected := intent.Desired
		if intent.Phase == "rolled_back" {
			expected = intent.Before
		}
		for path, want := range expected {
			target, _ := i.target(path)
			actual, _, err := installReadFile(target)
			if err != nil || !installSame(actual, want) {
				return fail("install_recovery_terminal_changed")
			}
		}
		return i.clear(intent)
	}
	if intent.Phase != "" && intent.Phase != "prepared" {
		return fail("install_recovery_marker_invalid")
	}
	return i.rollback(ctx, intent)
}
func (i *Installer) allowedTargets() map[string]bool {
	out := map[string]bool{"/etc/aiql/host-control.conf": true}
	for _, path := range installBundleSources {
		out[path] = true
	}
	for _, path := range installRetired {
		out[path] = true
	}
	for _, name := range deploymentUnitFiles() {
		out["/etc/systemd/system/"+name] = true
	}
	for _, name := range retiredRecoveryUnits {
		out["/etc/systemd/system/"+name] = true
	}
	for _, phase := range installRetiredPortfolio {
		for _, suffix := range []string{".timer", ".service"} {
			out["/etc/systemd/system/aiql-portfolio-paper-"+phase+suffix] = true
		}
	}
	return out
}
func (i *Installer) clear(intent installIntent) error {
	if err := i.cleanup(intent); err != nil {
		return err
	}
	if err := i.removeFile(i.pending); err != nil && !errors.Is(err, os.ErrNotExist) {
		return fail("install_pending_remove_failed")
	}
	return nil
}
func (i *Installer) cleanup(intent installIntent) error {
	if !validInstallDirectory(intent.Directory) {
		return fail("install_cleanup_scope_invalid")
	}
	dir := filepath.Join(i.state, intent.Directory)
	for _, items := range []map[string]installFile{intent.Before, intent.Desired} {
		for _, item := range items {
			if item.Stored == "" {
				continue
			}
			if filepath.Base(item.Stored) != item.Stored {
				return fail("install_cleanup_scope_invalid")
			}
			if err := i.removeFile(filepath.Join(dir, item.Stored)); err != nil && !errors.Is(err, os.ErrNotExist) {
				return fail("install_cleanup_failed")
			}
		}
	}
	if err := i.removeFile(dir); err != nil && !errors.Is(err, os.ErrNotExist) {
		return fail("install_cleanup_failed")
	}
	return nil
}

func validInstallDirectory(name string) bool {
	if len(name) != 48 || !strings.HasPrefix(name, "control-install-") {
		return false
	}
	_, err := hex.DecodeString(strings.TrimPrefix(name, "control-install-"))
	return err == nil
}
func installInfrastructureState(unit map[string]string) (recoveryObject, error) {
	if unit["LoadState"] == "not-found" && unit["ActiveState"] == "inactive" {
		return recoveryObject{"UnitFileState": "disabled", "ActiveState": "inactive"}, nil
	}
	if !recoveryHas([]string{"enabled", "disabled"}, unit["UnitFileState"]) || !recoveryHas([]string{"active", "inactive"}, unit["ActiveState"]) {
		return nil, fail("install_infrastructure_state_unknown")
	}
	return recoveryObject{"UnitFileState": unit["UnitFileState"], "ActiveState": unit["ActiveState"]}, nil
}
func (i *Installer) units(ctx context.Context, names []string) (recoveryUnits, error) {
	args := append([]string{"show"}, names...)
	args = append(args, "--property=Id,LoadState,UnitFileState,ActiveState,Job")
	result, err := i.cfg.Runner.Run(ctx, Command{Name: "systemctl", Args: args, Timeout: 3 * time.Second})
	if err != nil || (result.ExitCode != 0 && result.ExitCode != 4) {
		return nil, fail("install_unit_state_unknown")
	}
	out := recoveryUnits{}
	for _, block := range strings.Split(strings.ReplaceAll(strings.TrimSpace(string(result.Stdout)), "\r\n", "\n"), "\n\n") {
		unit := map[string]string{}
		for _, line := range strings.Split(block, "\n") {
			k, v, ok := strings.Cut(line, "=")
			if ok {
				unit[k] = v
			}
		}
		name := unit["Id"]
		if !recoveryHas(names, name) || out[name] != nil || !recoveryHas([]string{"loaded", "not-found"}, unit["LoadState"]) {
			return nil, fail("install_unit_state_unknown")
		}
		out[name] = unit
	}
	if len(out) != len(names) {
		return nil, fail("install_unit_state_unknown")
	}
	return out, nil
}
