package papercontrol

import (
	"bytes"
	"context"
	"errors"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

// The Owner's remaining host actions, the Go owner of the retired bash
// aiql-host: start, stop and logs of one environment's container, the
// Development and Dashboard component releases, the isolated verification of a
// Runtime candidate image, the Development Tool run, the two Host Tool routes,
// the Live skeleton staged from the running Paper, and the configuration mounts
// the Dashboard runner consumes. None of them changes the Paper container, a
// trading timer, a Context or the Host Broker; the component releases and the
// candidate verification prove that with the protected-state fingerprint taken
// before and after.

const (
	developmentContainer = "aiql-development"
	dashboardUnit        = "aiql-dashboard.service"
	dashboardContainer   = "aiql-dashboard-paper"
	dashboardRunnerPath  = "/usr/local/bin/aiql-dashboard-paper-run"
	dashboardHealthURL   = "http://127.0.0.1:8088/healthz"
	hostToolWorker       = "/usr/local/bin/historical_market.py"
	hostToolContainer    = "aiql-host-tool"
	hostToolRequestBound = 65536
)

var logLinesPattern = regexp.MustCompile(`^[1-9][0-9]{0,3}$`)

// environmentLock is the lock the retired host took for one environment: the
// Development lock for Development, the Paper control lock otherwise.
func (c *Controller) environmentLock(ctx context.Context, environment string) (Unlock, error) {
	if environment == "development" {
		return c.recovery.lock(ctx, "development-control.lock")
	}
	return c.recovery.lock(ctx, "control.lock")
}

// ownerStoppedMarker, in the host state directory, records that the Owner
// stopped Paper with `stop paper`: the container's ID and the moment it
// finished. Heal and the watchdog leave Paper alone only while that same
// container is still exited at that same moment and no Recovery Gate stands;
// a container started (and perhaps stopped) since, or recreated, no longer
// matches. `start paper` and any release that recreates Paper remove it.
const ownerStoppedMarker = "paper.stopped-by-owner"

func ownerStoppedPath(cfg Config) string { return filepath.Join(cfg.StateDir, ownerStoppedMarker) }

// ownerStopState is "absent" without a record, "honoured" while the record
// describes the stopped Paper container exactly, "stale" when it does not, and
// "unknown" when the record or docker cannot be read. A container that never
// started (created) has the zero finish time docker reports for it, and is
// honoured the same way; one that ran since has a later state or finish time.
// The record compares as written, like the watchdog's shell does.
func ownerStopState(ctx context.Context, cfg Config) string {
	if _, err := os.Lstat(ownerStoppedPath(cfg)); errors.Is(err, os.ErrNotExist) {
		return "absent"
	}
	raw, err := readBounded(ownerStoppedPath(cfg), 4096)
	if err != nil {
		return "unknown"
	}
	row, err := hostRun(ctx, cfg, "paper_container_unknown", 10*time.Second, "docker", "inspect", "--format", "{{.Id}} {{.State.Status}} {{.State.FinishedAt}}", cfg.Paper)
	if err != nil {
		return "unknown"
	}
	fields := strings.Fields(string(row))
	if len(fields) == 3 && (fields[1] == "exited" || fields[1] == "created") && fields[0]+" "+fields[2] == strings.TrimRight(string(raw), "\n") {
		return "honoured"
	}
	return "stale"
}

// containerPresent says whether docker knows a container of exactly this name.
func containerPresent(ctx context.Context, cfg Config, name string) (bool, error) {
	found, err := hostRun(ctx, cfg, "paper_container_unknown", 30*time.Second, "docker", "ps", "-a", "--filter", "name=^/"+name+"$", "--format", "{{.Names}}")
	if err != nil {
		return false, err
	}
	if len(found) != 0 && string(found) != name {
		return false, fail("paper_container_unknown")
	}
	return len(found) != 0, nil
}

// ContainerStart starts one environment's existing container. Live is never
// started. Paper is not started under a Recovery Gate and, when its container
// is absent, is rebuilt only by the release path, which owns the pending record
// and the rollback. An absent Development container is rebuilt from its own
// current pointer.
func (c *Controller) ContainerStart(ctx context.Context, environment string) (map[string]any, error) {
	name, err := containerName(c.cfg, environment)
	if err != nil {
		return nil, err
	}
	if environment == "live" {
		return nil, fail("live_start_forbidden")
	}
	unlock, err := c.environmentLock(ctx, environment)
	if err != nil {
		return nil, err
	}
	defer unlock()
	out := map[string]any{"status": "started", "environment": environment, "container": name, "recreated": false, "transaction_authority": false, "live_effect": "none"}
	if environment == "development" {
		recreated, err := c.startDevelopment(ctx)
		if err != nil {
			return nil, err
		}
		out["recreated"] = recreated
		return out, nil
	}
	if recoveryExists(c.recovery.gate) {
		return nil, fail("recovery_gate_present")
	}
	if _, err := hostRun(ctx, c.cfg, "paper_container_start_failed", 2*time.Minute, "docker", "start", name); err == nil {
		// The Owner's start ends the Owner's stop; heal may act again.
		if err := os.Remove(ownerStoppedPath(c.cfg)); err != nil && !os.IsNotExist(err) {
			return nil, fail("paper_owner_stop_uncleared")
		}
		return out, nil
	}
	present, err := containerPresent(ctx, c.cfg, name)
	if err != nil {
		return nil, err
	}
	if !present {
		return nil, fail("paper_container_absent")
	}
	return nil, fail("paper_container_start_failed")
}

// startDevelopment starts the Development container, rebuilding it from its
// current pointer when docker no longer has it; it reports a rebuild.
func (c *Controller) startDevelopment(ctx context.Context) (bool, error) {
	if _, err := hostRun(ctx, c.cfg, "paper_container_start_failed", 2*time.Minute, "docker", "start", developmentContainer); err == nil {
		return false, nil
	}
	present, err := containerPresent(ctx, c.cfg, developmentContainer)
	if err != nil {
		return false, err
	}
	if present {
		return false, fail("paper_container_start_failed")
	}
	image, err := deploymentPointer(c.cfg, "development")
	if err != nil {
		return false, err
	}
	if image == "" {
		return false, fail("paper_pointer_missing")
	}
	d, err := NewDeployment(c.cfg)
	if err != nil {
		return false, err
	}
	if err := d.createContainer(ctx, "development", image, false); err != nil {
		return false, err
	}
	if _, err := hostRun(ctx, c.cfg, "paper_container_start_failed", 2*time.Minute, "docker", "start", developmentContainer); err != nil {
		return false, err
	}
	return true, nil
}

// ContainerStop stops one environment's container. Stopping the Live skeleton
// only reduces risk and waits for nothing. Paper is stopped only from a
// verified pause: the trading timers disabled and inactive, no trading or
// failure-safety service running, no Recovery Gate (Status and Reconcile need
// the container) and no tick holding its lock, so no order step is cut and no
// tick can fail against the stopped container and raise a Gate that nothing
// could then reach. The Gate is checked again under the tick lock, as heal
// does, because failure safety does not take that lock.
func (c *Controller) ContainerStop(ctx context.Context, environment string) (map[string]any, error) {
	name, err := containerName(c.cfg, environment)
	if err != nil {
		return nil, err
	}
	if environment != "live" {
		unlock, err := c.environmentLock(ctx, environment)
		if err != nil {
			return nil, err
		}
		defer unlock()
	}
	if environment == "paper" {
		if recoveryExists(c.recovery.gate) {
			return nil, fail("recovery_gate_present")
		}
		if err := c.recovery.paused(ctx); err != nil {
			return nil, err
		}
		if _, err := c.recovery.serviceState(ctx, false); err != nil {
			return nil, err
		}
		tick, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "portfolio-runtime.lock"), 0)
		if err != nil {
			return nil, fail("tick_in_progress")
		}
		defer tick()
		if recoveryExists(c.recovery.gate) {
			return nil, fail("recovery_gate_present")
		}
		// A trading service started by hand after the first check would fail
		// on the held tick lock and run its safety against a stopping container.
		if _, err := c.recovery.serviceState(ctx, false); err != nil {
			return nil, err
		}
	}
	if _, err := hostRun(ctx, c.cfg, "paper_container_stop_failed", 2*time.Minute, "docker", "stop", "-t", "20", name); err != nil {
		return nil, err
	}
	// Recorded under the control lock heal also takes, so heal cannot restart
	// the container between the stop and the record. The record names this
	// container and the moment it finished, so it describes only this stop.
	if environment == "paper" {
		identity, err := hostRun(ctx, c.cfg, "paper_owner_stop_unrecorded", 30*time.Second, "docker", "inspect", "--format", "{{.Id}} {{.State.FinishedAt}}", name)
		if err != nil || len(strings.Fields(string(identity))) != 2 {
			return nil, fail("paper_owner_stop_unrecorded")
		}
		if err := os.WriteFile(ownerStoppedPath(c.cfg), append(identity, '\n'), 0o600); err != nil {
			return nil, fail("paper_owner_stop_unrecorded")
		}
	}
	return map[string]any{"status": "stopped", "environment": environment, "container": name, "transaction_authority": false, "live_effect": "none"}, nil
}

// ContainerLogs returns the last lines of one environment's container log
// (journald keeps them; docker reads them back), between 1 and 9999 lines.
func (c *Controller) ContainerLogs(ctx context.Context, environment, lines string) (map[string]any, error) {
	name, err := containerName(c.cfg, environment)
	if err != nil {
		return nil, err
	}
	if !logLinesPattern.MatchString(lines) {
		return nil, fail("control_arguments_invalid")
	}
	result, err := c.cfg.Runner.Run(ctx, Command{Name: "docker", Args: []string{"logs", "--tail", lines, name}, Timeout: 30 * time.Second, ExtraFiles: []*os.File{}})
	if err != nil || result.ExitCode != 0 {
		return nil, fail("paper_container_logs_unavailable")
	}
	return map[string]any{"status": "observed", "environment": environment, "container": name, "stdout": textLines(result.Stdout), "stderr": textLines(result.Stderr), "transaction_authority": false, "live_effect": "none"}, nil
}

func textLines(raw []byte) []string {
	text := strings.TrimRight(string(raw), "\n")
	if text == "" {
		return []string{}
	}
	return strings.Split(text, "\n")
}

// boundedText keeps at most limit bytes of a Tool's output for the caller.
func boundedText(raw []byte, limit int) string {
	if len(raw) > limit {
		return string(raw[:limit])
	}
	return string(raw)
}

// RunTool runs one Development Tool request (quant-cloud-tool) inside the
// Development container, started for the run and stopped afterwards, under the
// Development lock only. Development mounts no Broker socket; the Tool's exit
// code and bounded output are the result, whatever they are.
func (c *Controller) RunTool(ctx context.Context, request string) (map[string]any, error) {
	if len(request) == 0 || !recoveryEncoded.MatchString(request) {
		return nil, fail("control_arguments_invalid")
	}
	unlock, err := c.recovery.lock(ctx, "development-control.lock")
	if err != nil {
		return nil, err
	}
	defer unlock()
	if _, err := c.startDevelopment(ctx); err != nil {
		return nil, err
	}
	defer func() {
		stopCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 2*time.Minute)
		defer cancel()
		_, _ = hostRun(stopCtx, c.cfg, "paper_container_stop_failed", 60*time.Second, "docker", "stop", "-t", "20", developmentContainer)
	}()
	result, err := c.cfg.Runner.Run(ctx, Command{Name: "docker", Args: []string{"exec", developmentContainer, containerRepository + "/bin/entrypoint", "quant-cloud-tool", "--request", request}, Timeout: 30 * time.Minute, ExtraFiles: []*os.File{}})
	if err != nil {
		return nil, fail("development_tool_failed")
	}
	status := "completed"
	if result.ExitCode != 0 {
		status = "failed"
	}
	return map[string]any{"status": status, "exit_code": result.ExitCode, "stdout": boundedText(result.Stdout, 1<<20), "stderr": boundedText(result.Stderr, 64<<10), "transaction_authority": false, "live_effect": "none"}, nil
}

// ReleaseDevelopment replaces the Development container with the exact local
// Runtime image, proves it comes up healthy, stops it again and shows that
// nothing protected changed. A known failure puts the previous image back (or
// removes the container when there was none) and says whether that restore was
// verified.
func (d *Deployment) ReleaseDevelopment(ctx context.Context, image string) (DeploymentResult, error) {
	unlock, err := d.recovery.lock(ctx, "development-control.lock")
	if err != nil {
		return nil, err
	}
	defer unlock()
	if err := requireLocalImage(ctx, d.cfg, image, "runtime"); err != nil {
		return nil, err
	}
	before, err := d.protectedState(ctx)
	if err != nil {
		return nil, err
	}
	previous, err := deploymentPointer(d.cfg, "development")
	if err != nil {
		return nil, err
	}
	state, stateErr := hostRun(ctx, d.cfg, "paper_container_unknown", 30*time.Second, "docker", "inspect", "--format", "{{.State.Status}}", developmentContainer)
	existed, wasRunning := stateErr == nil, string(state) == "running"
	err = d.deployDevelopment(ctx, image)
	if err == nil {
		if after, stateErr := d.protectedState(ctx); stateErr != nil || after != before {
			err = fail("paper_protected_state_changed")
		}
	}
	if err == nil {
		return DeploymentResult{"status": "deployed", "target": "development", "image": image, "protected_paper_state_unchanged": true, "live_effect": "none"}, nil
	}
	restored := d.restoreDevelopment(ctx, previous, existed, wasRunning)
	return nil, &Failure{Code: safeReason(err, "development_release_failed"), Details: map[string]any{"original_restored": restored}}
}

// deployDevelopment creates the Development container from the image, waits
// for its health and stops it again.
func (d *Deployment) deployDevelopment(ctx context.Context, image string) error {
	if err := d.createContainer(ctx, "development", image, false); err != nil {
		return err
	}
	if _, err := hostRun(ctx, d.cfg, "paper_container_start_failed", 2*time.Minute, "docker", "start", developmentContainer); err != nil {
		return err
	}
	if err := d.waitHealthy(ctx, "development"); err != nil {
		return err
	}
	_, err := hostRun(ctx, d.cfg, "paper_container_stop_failed", 60*time.Second, "docker", "stop", "-t", "20", developmentContainer)
	return err
}

// restoreDevelopment puts the previous Development image back after a failed
// release, running again only when it was running before, or removes the
// container and its pointer when there was no previous image. It reports
// whether the restored state was verified: a container that existed without a
// pointer is gone, not restored, and a restored container whose health never
// came is stopped and reported as not restored.
func (d *Deployment) restoreDevelopment(ctx context.Context, previous string, existed, wasRunning bool) bool {
	restoreCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 10*time.Minute)
	defer cancel()
	if previous == "" {
		if _, err := hostRun(restoreCtx, d.cfg, "paper_container_remove_failed", 60*time.Second, "docker", "rm", "-f", developmentContainer); err != nil {
			return false
		}
		pointer := filepath.Join(d.deployments, "development.current")
		if err := os.Remove(pointer); err != nil && !errors.Is(err, os.ErrNotExist) {
			return false
		}
		return !existed && !recoveryExists(pointer)
	}
	if d.createContainer(restoreCtx, "development", previous, false) != nil {
		return false
	}
	if _, err := hostRun(restoreCtx, d.cfg, "paper_container_start_failed", 2*time.Minute, "docker", "start", developmentContainer); err != nil {
		return false
	}
	if d.waitHealthy(restoreCtx, "development") != nil {
		_, _ = hostRun(restoreCtx, d.cfg, "paper_container_stop_failed", 60*time.Second, "docker", "stop", "-t", "20", developmentContainer)
		return false
	}
	running, err := hostRun(restoreCtx, d.cfg, "paper_container_unknown", 30*time.Second, "docker", "inspect", "--format", "{{.Image}}", developmentContainer)
	pointer, pointerErr := deploymentPointer(d.cfg, "development")
	if err != nil || string(running) != previous || pointerErr != nil || pointer != previous {
		return false
	}
	if wasRunning {
		return true
	}
	if _, err := hostRun(restoreCtx, d.cfg, "paper_container_stop_failed", 60*time.Second, "docker", "stop", "-t", "20", developmentContainer); err != nil {
		return false
	}
	state, err := hostRun(restoreCtx, d.cfg, "paper_container_unknown", 30*time.Second, "docker", "inspect", "--format", "{{.State.Status}}", developmentContainer)
	return err == nil && string(state) == "exited"
}

type dashboardFiles struct{ runner, unit, pointer string }

// dashboardPaths are the three host files a Dashboard release owns.
func dashboardPaths(cfg Config) dashboardFiles {
	runner := cfg.Configuration["dashboard_runner"]
	if runner == "" {
		runner = dashboardRunnerPath
	}
	systemd := cfg.Configuration["systemd_dir"]
	if systemd == "" {
		systemd = "/etc/systemd/system"
	}
	return dashboardFiles{runner: runner, unit: filepath.Join(systemd, dashboardUnit), pointer: filepath.Join(cfg.Root, "deployments", "dashboard.current")}
}

func dashboardURL(cfg Config) string {
	if url := cfg.Configuration["dashboard_healthz"]; url != "" {
		return url
	}
	return dashboardHealthURL
}

// dashboardBackup is what a Dashboard release replaces, recorded before the
// first change so a known failure can put it back exactly.
type dashboardBackup struct {
	pointer, runner, unit          []byte
	hadPointer, hadRunner, hadUnit bool
	wasEnabled, wasActive          bool
	image                          string
}

// hostFile reads a host file a release replaces; one that is absent is
// recorded as absent, one that is anything but a regular file stops the
// release before it changes anything.
func hostFile(path string) ([]byte, bool, error) {
	info, err := os.Lstat(path)
	if errors.Is(err, os.ErrNotExist) {
		return nil, false, nil
	}
	if err != nil || !info.Mode().IsRegular() {
		return nil, false, fail("dashboard_host_file_invalid")
	}
	raw, err := deploymentRead(path, 16*1024*1024)
	if err != nil {
		return nil, false, fail("dashboard_host_file_invalid")
	}
	return raw, true, nil
}

// restoreFile puts a replaced host file back exactly or removes one that did
// not exist; it reports whether the restored state was verified.
func restoreFile(path string, content []byte, existed bool, mode os.FileMode) bool {
	if !existed {
		err := os.Remove(path)
		return (err == nil || errors.Is(err, os.ErrNotExist)) && !recoveryExists(path)
	}
	if installAtomic(path, content, mode) != nil {
		return false
	}
	raw, err := deploymentRead(path, 16*1024*1024)
	return err == nil && bytes.Equal(raw, content)
}

func unitActive(ctx context.Context, cfg Config, unit string) bool {
	_, err := hostRun(ctx, cfg, "host_unit_state_unknown", 10*time.Second, "systemctl", "is-active", "--quiet", unit)
	return err == nil
}

func unitEnabled(ctx context.Context, cfg Config, unit string) bool {
	_, err := hostRun(ctx, cfg, "host_unit_state_unknown", 10*time.Second, "systemctl", "is-enabled", "--quiet", unit)
	return err == nil
}

// ReleaseDashboard installs the Dashboard runner and unit the exact local
// Dashboard image carries, points dashboard.current at the image and restarts
// the service until its health endpoint answers from that image, then shows
// that nothing protected changed. The files it replaces are recorded first; a
// known failure restores them, the enable state and the running state the
// service had, and says whether that restore was verified.
func (d *Deployment) ReleaseDashboard(ctx context.Context, image string) (DeploymentResult, error) {
	unlock, err := d.recovery.lock(ctx, "dashboard-control.lock")
	if err != nil {
		return nil, err
	}
	defer unlock()
	if err := requireLocalImage(ctx, d.cfg, image, "dashboard"); err != nil {
		return nil, err
	}
	before, err := d.protectedState(ctx)
	if err != nil {
		return nil, err
	}
	paths := dashboardPaths(d.cfg)
	var backup dashboardBackup
	if backup.pointer, backup.hadPointer, err = hostFile(paths.pointer); err != nil {
		return nil, err
	}
	if backup.runner, backup.hadRunner, err = hostFile(paths.runner); err != nil {
		return nil, err
	}
	if backup.unit, backup.hadUnit, err = hostFile(paths.unit); err != nil {
		return nil, err
	}
	if backup.hadUnit {
		backup.wasEnabled = unitEnabled(ctx, d.cfg, dashboardUnit)
		backup.wasActive = unitActive(ctx, d.cfg, dashboardUnit)
		if backup.wasActive {
			running, err := hostRun(ctx, d.cfg, "dashboard_container_unknown", 30*time.Second, "docker", "inspect", "--format", "{{.Image}}", dashboardContainer)
			if err != nil {
				return nil, err
			}
			backup.image = string(running)
		}
	}
	runner, unit, err := d.extractDashboardFiles(ctx, image)
	if err != nil {
		return nil, err
	}
	err = d.installDashboard(ctx, image, paths, backup.hadUnit, runner, unit)
	if err == nil {
		if after, stateErr := d.protectedState(ctx); stateErr != nil || after != before {
			err = fail("paper_protected_state_changed")
		}
	}
	if err == nil {
		return DeploymentResult{"status": "deployed", "target": "dashboard", "image": image, "protected_paper_state_unchanged": true, "live_effect": "none"}, nil
	}
	restored := d.restoreDashboard(ctx, paths, backup)
	return nil, &Failure{Code: safeReason(err, "dashboard_release_failed"), Details: map[string]any{"original_restored": restored}}
}

// extractDashboardFiles copies the runner and the unit out of the exact image
// through a never-started carrier container into a private staging directory.
func (d *Deployment) extractDashboardFiles(ctx context.Context, image string) ([]byte, []byte, error) {
	staging, err := os.MkdirTemp(d.cfg.StateDir, "dashboard-release.")
	if err != nil {
		return nil, nil, fail("dashboard_release_staging_failed")
	}
	defer os.RemoveAll(staging)
	carrier := "aiql-dashboard-release-" + recoveryNonce()[:12]
	defer func() {
		cleanupCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), time.Minute)
		defer cancel()
		_, _ = hostRun(cleanupCtx, d.cfg, "dashboard_release_extract_failed", 30*time.Second, "docker", "rm", "-f", carrier)
	}()
	for _, step := range [][]string{
		{"create", "--pull", "never", "--name", carrier, "--network", "none", "--entrypoint", "/bin/true", image},
		{"cp", carrier + ":/opt/aiql/host-control/aiql-dashboard-paper-run", filepath.Join(staging, "runner")},
		{"cp", carrier + ":/opt/aiql/host-control/" + dashboardUnit, filepath.Join(staging, "unit")},
	} {
		if _, err := hostRun(ctx, d.cfg, "dashboard_release_extract_failed", 2*time.Minute, "docker", step...); err != nil {
			return nil, nil, err
		}
	}
	runner, err := deploymentRead(filepath.Join(staging, "runner"), 1024*1024)
	if err != nil {
		return nil, nil, fail("dashboard_release_extract_failed")
	}
	unit, err := deploymentRead(filepath.Join(staging, "unit"), 64*1024)
	if err != nil {
		return nil, nil, fail("dashboard_release_extract_failed")
	}
	return runner, unit, nil
}

// installDashboard is the release's forward path: the service stopped, the
// three files replaced, the unit reloaded, enabled and restarted, the health
// endpoint answering from the exact image.
func (d *Deployment) installDashboard(ctx context.Context, image string, paths dashboardFiles, hadUnit bool, runner, unit []byte) error {
	if hadUnit {
		if _, err := hostRun(ctx, d.cfg, "dashboard_service_stop_failed", 60*time.Second, "systemctl", "stop", dashboardUnit); err != nil {
			return err
		}
	}
	if err := installAtomic(paths.runner, runner, 0o755); err != nil {
		return err
	}
	if err := installAtomic(paths.unit, unit, 0o644); err != nil {
		return err
	}
	if err := writePointer(paths.pointer, image); err != nil {
		return err
	}
	for _, step := range []struct {
		args []string
		code string
	}{{[]string{"daemon-reload"}, "dashboard_unit_reload_failed"}, {[]string{"enable", dashboardUnit}, "dashboard_unit_enable_failed"}, {[]string{"restart", dashboardUnit}, "dashboard_unit_restart_failed"}} {
		if _, err := hostRun(ctx, d.cfg, step.code, 2*time.Minute, "systemctl", step.args...); err != nil {
			return err
		}
	}
	if err := waitDashboardHealthy(ctx, d.cfg); err != nil {
		return err
	}
	running, err := hostRun(ctx, d.cfg, "dashboard_container_unknown", 30*time.Second, "docker", "inspect", "--format", "{{.Image}}", dashboardContainer)
	if err != nil || string(running) != image {
		return fail("dashboard_image_mismatch")
	}
	return nil
}

// restoreDashboard puts the recorded files, enable state and running state
// back after a failed release; on a first install it removes what the release
// added. It reports whether the restored state was verified.
func (d *Deployment) restoreDashboard(ctx context.Context, paths dashboardFiles, backup dashboardBackup) bool {
	restoreCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 10*time.Minute)
	defer cancel()
	ok := true
	_, _ = hostRun(restoreCtx, d.cfg, "dashboard_service_stop_failed", 60*time.Second, "systemctl", "stop", dashboardUnit)
	_, _ = hostRun(restoreCtx, d.cfg, "dashboard_unit_disable_failed", 60*time.Second, "systemctl", "disable", dashboardUnit)
	ok = restoreFile(paths.pointer, backup.pointer, backup.hadPointer, 0o644) && ok
	ok = restoreFile(paths.runner, backup.runner, backup.hadRunner, 0o755) && ok
	ok = restoreFile(paths.unit, backup.unit, backup.hadUnit, 0o644) && ok
	if _, err := hostRun(restoreCtx, d.cfg, "dashboard_unit_reload_failed", 60*time.Second, "systemctl", "daemon-reload"); err != nil {
		ok = false
	}
	if !backup.hadUnit {
		// A first install leaves no service: inactive, no running container,
		// nothing wanted by the target.
		state, err := hostRun(restoreCtx, d.cfg, "host_unit_state_unknown", 10*time.Second, "systemctl", "show", dashboardUnit, "--property=ActiveState", "--value")
		if err != nil || string(state) != "inactive" {
			ok = false
		}
		if running, err := hostRun(restoreCtx, d.cfg, "dashboard_container_unknown", 30*time.Second, "docker", "inspect", "--format", "{{.State.Status}}", dashboardContainer); err == nil && string(running) == "running" {
			ok = false
		}
		if recoveryExists(filepath.Join(filepath.Dir(paths.unit), "multi-user.target.wants", dashboardUnit)) {
			ok = false
		}
		return ok
	}
	if backup.wasEnabled {
		if _, err := hostRun(restoreCtx, d.cfg, "dashboard_unit_enable_failed", 60*time.Second, "systemctl", "enable", dashboardUnit); err != nil || !unitEnabled(restoreCtx, d.cfg, dashboardUnit) {
			ok = false
		}
	} else if unitEnabled(restoreCtx, d.cfg, dashboardUnit) {
		ok = false
	}
	if !ok {
		return false
	}
	if backup.wasActive {
		if _, err := hostRun(restoreCtx, d.cfg, "dashboard_unit_restart_failed", 2*time.Minute, "systemctl", "restart", dashboardUnit); err != nil {
			return false
		}
		if waitDashboardHealthy(restoreCtx, d.cfg) != nil {
			return false
		}
		running, err := hostRun(restoreCtx, d.cfg, "dashboard_container_unknown", 30*time.Second, "docker", "inspect", "--format", "{{.Image}}", dashboardContainer)
		return err == nil && string(running) == backup.image
	}
	state, err := hostRun(restoreCtx, d.cfg, "host_unit_state_unknown", 10*time.Second, "systemctl", "show", dashboardUnit, "--property=ActiveState", "--value")
	return err == nil && string(state) == "inactive"
}

// waitDashboardHealthy waits (36 seconds, bounded) for the health endpoint.
func waitDashboardHealthy(ctx context.Context, cfg Config) error {
	for attempt := 0; attempt < 18; attempt++ {
		if _, ok := dashboardHealth(ctx, dashboardURL(cfg), 2*time.Second); ok {
			return nil
		}
		if err := hostSleep(ctx, 2*time.Second); err != nil {
			break
		}
	}
	return fail("dashboard_unhealthy")
}

// dashboardHealth asks the local health endpoint directly (no proxy, no
// redirect). It returns the answer's object whenever the endpoint answered at
// all (reachable) and whether that answer is the healthy Paper read-only one.
func dashboardHealth(ctx context.Context, url string, timeout time.Duration) (recoveryObject, bool) {
	requestCtx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	request, err := http.NewRequestWithContext(requestCtx, http.MethodGet, url, nil)
	if err != nil {
		return nil, false
	}
	client := &http.Client{Transport: &http.Transport{Proxy: nil, DisableKeepAlives: true}, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	response, err := client.Do(request)
	if err != nil {
		return nil, false
	}
	defer response.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(response.Body, 64*1024))
	value, decodeErr := recoveryJSON(raw)
	if err != nil || decodeErr != nil {
		value = recoveryObject{}
	}
	return value, err == nil && decodeErr == nil && response.StatusCode == http.StatusOK && value["status"] == "ok" && value["mode"] == "paper" && value["read_only"] == true
}

// VerifyRuntime starts the exact local Runtime image as an isolated candidate
// (no network, read-only, the Runtime user, a private empty state directory)
// and proves the Runtime's own check passes, then removes everything it made
// and shows that nothing protected changed. It admits nothing: a release still
// verifies the image itself.
func (d *Deployment) VerifyRuntime(ctx context.Context, image string) (DeploymentResult, error) {
	unlock, err := d.cfg.Locks.Lock(ctx, filepath.Join(d.cfg.StateDir, "candidate-control.lock"), 10*time.Second)
	if err != nil {
		return nil, err
	}
	defer unlock()
	before, err := d.protectedState(ctx)
	if err != nil {
		return nil, err
	}
	if err := requireLocalImage(ctx, d.cfg, image, "runtime"); err != nil {
		return nil, err
	}
	directory, err := os.MkdirTemp(d.cfg.StateDir, "candidate.")
	if err != nil {
		return nil, fail("paper_candidate_storage_unavailable")
	}
	name := "aiql-runtime-candidate-" + recoveryNonce()[:12]
	defer func() {
		cleanupCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), time.Minute)
		defer cancel()
		_, _ = hostRun(cleanupCtx, d.cfg, "paper_candidate_cleanup_failed", 30*time.Second, "docker", "rm", "-f", name)
		_ = os.RemoveAll(directory)
	}()
	if err := hostChown(directory, runtimeImageUID, runtimeImageUID); err != nil {
		return nil, fail("paper_candidate_storage_unavailable")
	}
	create := []string{"create", "--pull", "never", "--name", name, "--network", "none", "--read-only", "--user", "10001:10001",
		"--memory", "512m", "--cpus", "1", "--pids-limit", "128", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
		"--tmpfs", "/tmp:rw,nosuid,nodev,size=256m", "--tmpfs", "/run/aiql:rw,nosuid,nodev,uid=10001,gid=10001",
		"--env", "AIQL_ENVIRONMENT=development", "--env", "AIQL_INITIALIZE_DB=true",
		"--env", "AIQL_TRANSACTION_AUTHORITY=false", "--env", "AIQL_LIVE_EFFECT=none",
		"--mount", "type=bind,source=" + directory + ",target=" + containerState, image}
	if _, err := hostRun(ctx, d.cfg, "paper_candidate_create_failed", 2*time.Minute, "docker", create...); err != nil {
		return nil, err
	}
	if _, err := hostRun(ctx, d.cfg, "paper_candidate_start_failed", 2*time.Minute, "docker", "start", name); err != nil {
		return nil, err
	}
	healthy := false
	for attempt := 0; attempt < 18; attempt++ {
		if _, err := hostRun(ctx, d.cfg, "paper_candidate_unhealthy", 30*time.Second, "docker", "exec", name, containerRepository+"/bin/entrypoint", "quant-cloud-runtime", "check", "--environment", "development", "--db", containerState+"/runtime.sqlite3"); err == nil {
			healthy = true
			break
		}
		if err := hostSleep(ctx, 2*time.Second); err != nil {
			break
		}
	}
	if !healthy {
		return nil, fail("paper_candidate_unhealthy")
	}
	if after, err := d.protectedState(ctx); err != nil || after != before {
		return nil, fail("paper_candidate_protected_state_changed")
	}
	return DeploymentResult{"status": "candidate_verified", "image": image, "protected_paper_state_unchanged": true, "broker_access": false, "live_effect": "none"}, nil
}

// RunHostTool runs one Host Tool request on the route the bundle's worker
// assigns it. A bounded historical Market read runs as a transient systemd
// service under the Broker account with the Development Market data root as
// its only writable path, never taking the Paper control lock; every other
// request is the legacy route through the Paper image against the Host Broker
// socket, under the control lock and only while no Recovery Gate stands.
func (c *Controller) RunHostTool(ctx context.Context, request string) (map[string]any, error) {
	if len(request) == 0 || len(request) > hostToolRequestBound || !recoveryEncoded.MatchString(request) {
		return nil, fail("host_tool_request_invalid")
	}
	route, err := hostRun(ctx, c.cfg, "host_tool_request_invalid", 30*time.Second, "python3", "-B", hostToolWorker, "--route", request)
	if err != nil {
		return nil, err
	}
	switch string(route) {
	case "historical":
		return c.historicalMarketRead(ctx, request)
	case "legacy":
		return c.legacyHostTool(ctx, request)
	}
	return nil, fail("host_tool_route_invalid")
}

// marketDataRoot is the Development Shioaji data root the historical reader
// writes: created below the host root without following a link, group-writable
// for the Runtime group with the setgid bit, like the retired host prepared it.
func (c *Controller) marketDataRoot() (string, error) {
	root := filepath.Join(c.cfg.Root, "development", "workspace", "data", "market", "shioaji")
	if err := ownedDirectory(c.cfg.Root, root, os.ModeSetgid|0o770, runtimeImageUID, runtimeImageUID); err != nil {
		return "", fail("host_tool_data_root_invalid")
	}
	err := filepath.WalkDir(root, func(path string, entry os.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if entry.Type()&os.ModeSymlink != 0 {
			return errors.New("link in the market data root")
		}
		if !entry.IsDir() {
			return nil
		}
		info, err := entry.Info()
		if err != nil {
			return err
		}
		if err := hostChown(path, -1, runtimeImageUID); err != nil {
			return err
		}
		return os.Chmod(path, info.Mode().Perm()|0o070|os.ModeSetgid)
	})
	if err != nil {
		return "", fail("host_tool_data_root_invalid")
	}
	return root, nil
}

func (c *Controller) historicalMarketRead(ctx context.Context, request string) (map[string]any, error) {
	unlock, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "market-read-control.lock"), 0)
	if err != nil {
		return nil, fail("host_tool_busy")
	}
	defer unlock()
	image, err := deploymentPointer(c.cfg, "paper")
	if err != nil {
		return nil, err
	}
	if image == "" {
		return nil, fail("paper_pointer_missing")
	}
	root, err := c.marketDataRoot()
	if err != nil {
		return nil, err
	}
	args := []string{"--quiet", "--wait", "--pipe", "--collect", "--unit=aiql-historical-market",
		"--property=User=" + brokerUser, "--property=Group=" + runtimeGroup, "--property=SupplementaryGroups=" + brokerUser,
		"--property=MemoryMax=512M", "--property=CPUQuota=100%", "--property=RuntimeMaxSec=180",
		"--property=TimeoutStopSec=10", "--property=KillMode=control-group", "--property=NoNewPrivileges=true",
		"--property=PrivateTmp=true", "--property=ProtectSystem=strict", "--property=ProtectHome=true",
		"--property=RuntimeDirectory=aiql-historical-market", "--property=RuntimeDirectoryMode=0750",
		"--property=ReadWritePaths=" + root, "--property=UMask=0007",
		"--property=ReadOnlyPaths=" + secretsRuntimeDirectory(c.cfg),
		"--property=InaccessiblePaths=-" + filepath.Dir(newHostBroker(c.cfg).socket) + " -" + filepath.Join(c.cfg.Root, "paper"),
		"--property=RestrictAddressFamilies=AF_INET AF_INET6",
		"/usr/bin/python3", "-B", hostToolWorker, "--image", image, request}
	result, err := c.cfg.Runner.Run(ctx, Command{Name: "systemd-run", Args: args, Timeout: 200 * time.Second, ExtraFiles: []*os.File{}})
	if err != nil {
		return nil, fail("host_tool_failed")
	}
	return hostToolResult("historical", result)
}

// hostToolResult keeps only the Tool's one envelope; a failed run keeps its
// exit code (PublicDetails passes it bounded), never its text.
func hostToolResult(route string, result CommandResult) (map[string]any, error) {
	if result.ExitCode != 0 {
		if result.ExitCode == 124 {
			return nil, fail("host_tool_timeout")
		}
		return nil, &Failure{Code: "host_tool_failed", Details: map[string]any{"exit_code": result.ExitCode}}
	}
	envelope, err := receiptObject(result.Stdout)
	if err != nil {
		return nil, fail("host_tool_response_invalid")
	}
	return map[string]any{"status": "completed", "route": route, "envelope": envelope, "transaction_authority": false, "live_effect": "none"}, nil
}

// legacyHostTool runs the Owner's Broker or market request in the Paper image
// against the Host Broker. The route stays reachable under a Recovery Gate:
// Status, Reconcile and the Close the gateway admits are what a Gate waits
// for, and the gateway itself refuses fresh exposure at the Broker boundary.
// The Broker is (re)installed for the Paper image only without a Gate and only
// under the tick lock, so no order step in flight is cut; under a Gate the
// Broker must already be serving that image.
func (c *Controller) legacyHostTool(ctx context.Context, request string) (map[string]any, error) {
	unlock, err := c.recovery.lock(ctx, "control.lock")
	if err != nil {
		return nil, err
	}
	defer unlock()
	image, err := deploymentPointer(c.cfg, "paper")
	if err != nil {
		return nil, err
	}
	if image == "" {
		return nil, fail("paper_pointer_missing")
	}
	if err := requireShioajiCopies(c.cfg); err != nil {
		return nil, err
	}
	if err := c.legacyHostBroker(ctx, image); err != nil {
		return nil, err
	}
	paper := filepath.Join(c.cfg.Root, "paper")
	_, _ = hostRun(ctx, c.cfg, "host_tool_failed", 30*time.Second, "docker", "rm", "-f", hostToolContainer)
	defer func() {
		cleanupCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), time.Minute)
		defer cancel()
		_, _ = hostRun(cleanupCtx, c.cfg, "host_tool_failed", 30*time.Second, "docker", "rm", "-f", hostToolContainer)
	}()
	args := []string{"run", "--rm", "--pull", "never", "--name", hostToolContainer, "--network", "none", "--memory", "128m", "--cpus", "0.5",
		"--read-only", "--security-opt", "no-new-privileges:true", "--cap-drop", "ALL",
		"--mount", "type=bind,source=" + filepath.Dir(newHostBroker(c.cfg).socket) + ",target=/run/aiql-broker,readonly",
		"--mount", "type=bind,source=" + filepath.Join(paper, "runtime") + ",target=" + containerState}
	for _, dir := range []string{"data", "risk", "execution", "broker", "automation"} {
		args = append(args, "--mount", "type=bind,source="+filepath.Join(paper, "workspace", dir)+",target="+containerWorkspace+"/"+dir)
	}
	args = append(args, "--mount", "type=bind,source="+filepath.Join(paper, "exports")+",target="+containerWorkspace+"/exports",
		"--tmpfs", "/tmp:rw,noexec,nosuid,size=16m", "--tmpfs", "/home/aiql:rw,noexec,nosuid,size=16m",
		image, "quant-host-tool", "--request", request)
	result, err := c.cfg.Runner.Run(ctx, Command{Name: "docker", Args: args, Timeout: 30 * time.Minute, ExtraFiles: []*os.File{}})
	if err != nil {
		return nil, fail("host_tool_failed")
	}
	return hostToolResult("legacy", result)
}

// legacyHostBroker makes sure the Host Broker serves the Paper image before a
// legacy Tool request. A Broker that already serves the image is used as it
// is, Gate or not. Otherwise the route installs it only from a verified pause
// (trading timers disabled and inactive, no trading or safety service running)
// and without a Recovery Gate, under the tick lock like install-host-broker:
// with Paper active, a failed tick could start a failure-safety close that the
// restart would cut, so the route refuses instead and heal or the Owner's
// install-host-broker repair the Broker. The lock is released before the Tool
// runs.
func (c *Controller) legacyHostBroker(ctx context.Context, image string) error {
	broker := newHostBroker(c.cfg)
	serving := func() bool {
		target, err := os.Readlink(broker.current)
		return err == nil && target == filepath.Join(broker.releases, strings.TrimPrefix(image, "sha256:")) && broker.active(ctx)
	}
	if serving() {
		return nil
	}
	if recoveryExists(c.recovery.gate) {
		return fail("host_broker_unavailable")
	}
	if err := c.recovery.paused(ctx); err != nil {
		return fail("host_broker_unavailable")
	}
	if _, err := c.recovery.serviceState(ctx, false); err != nil {
		return fail("host_broker_unavailable")
	}
	tick, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "portfolio-runtime.lock"), 10*time.Second)
	if err != nil {
		return fail("tick_in_progress")
	}
	defer tick()
	// Failure safety does not take the tick lock: the Gate and the services are
	// checked again under it, right before the install.
	if recoveryExists(c.recovery.gate) {
		return fail("host_broker_unavailable")
	}
	if _, err := c.recovery.serviceState(ctx, false); err != nil {
		return fail("host_broker_unavailable")
	}
	_, err = hostBrokerInstall(ctx, c.cfg, image)
	return err
}

// StageLive rebuilds the stopped Live skeleton from the exact image the healthy
// Paper container runs, so the skeleton follows the Paper release. It never
// starts it: Live stays closed until the Owner's own separate decision.
func (d *Deployment) StageLive(ctx context.Context) (DeploymentResult, error) {
	unlock, err := d.lock(ctx)
	if err != nil {
		return nil, err
	}
	defer unlock()
	if recoveryExists(d.gate) {
		return nil, fail("recovery_gate_present")
	}
	image, err := deploymentPointer(d.cfg, "paper")
	if err != nil {
		return nil, err
	}
	if image == "" {
		return nil, fail("paper_pointer_missing")
	}
	state, err := hostRun(ctx, d.cfg, "paper_container_unknown", 30*time.Second, "docker", "inspect", "--format", "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}", d.cfg.Paper)
	if err != nil || string(state) != "running healthy" {
		return nil, fail("paper_container_unhealthy")
	}
	running, err := hostRun(ctx, d.cfg, "paper_container_unknown", 30*time.Second, "docker", "inspect", "--format", "{{.Image}}", d.cfg.Paper)
	if err != nil || string(running) != image {
		return nil, fail("paper_image_mismatch")
	}
	if err := d.createContainer(ctx, "live", image, false); err != nil {
		return nil, err
	}
	live, err := hostRun(ctx, d.cfg, "paper_live_state_unknown", 30*time.Second, "docker", "inspect", "--format", "{{.State.Status}}", "aiql-live")
	if err != nil || !recoveryHas([]string{"created", "exited"}, string(live)) {
		return nil, fail("paper_live_isolation_unknown")
	}
	return DeploymentResult{"status": "live_skeleton_staged", "image": image, "state": string(live), "transaction_authority": false, "live_effect": "none"}, nil
}

// ConfigurationMounts lists the read-only strategy configuration mounts the
// Paper container was created with, so the Dashboard runner mounts the same
// immutable configuration; without a configuration pointer the list is empty.
func (d *Deployment) ConfigurationMounts() (DeploymentResult, error) {
	mounts, err := d.paperConfigurationMounts()
	if err != nil {
		return nil, err
	}
	rows := []any{}
	for _, mount := range mounts {
		rows = append(rows, map[string]any{"source": mount.Source, "target": mount.Target})
	}
	return DeploymentResult{"status": "ok", "mounts": rows, "transaction_authority": false, "live_effect": "none"}, nil
}
