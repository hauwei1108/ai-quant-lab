package papercontrol

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"runtime"
	"sort"
	"strings"
	"time"
)

type Deployment struct {
	cfg                                                                                                             Config
	recovery                                                                                                        *Recovery
	paper, runtime, mirror, deployments, candidates, dailyCandidates, pendingPath, gate, pointer, selector, systemd string
	processStopped                                                                                                  func(recoveryObject) (bool, error)
	mutationContainerID                                                                                             string
	operationGate                                                                                                   *recoveryGateStamp
	installerFactory                                                                                                func(Config) (*Installer, error)
	pendingWrite                                                                                                    func(string, []byte) error
	pendingRemove                                                                                                   func(string) error
	idleWait, idlePoll                                                                                              time.Duration
}
type DeploymentResult map[string]any

// deploymentUnsafe carries only classified diagnostics; PublicError filters
// details through Failure.PublicDetails before they leave the module.
type deploymentUnsafe struct {
	code    string
	details map[string]any
}

func (e *deploymentUnsafe) Error() string { return e.code }
func unsafeDeployment(code string) error  { return &deploymentUnsafe{code: code} }
func deploymentUnsafeError(err error) bool {
	var unsafe *deploymentUnsafe
	return errors.As(err, &unsafe)
}
func deploymentCode(err error) string {
	var f *Failure
	if errors.As(err, &f) {
		return f.Code
	}
	var unsafe *deploymentUnsafe
	if errors.As(err, &unsafe) {
		return unsafe.code
	}
	return "paper_deployment_failed"
}

var deploymentContexts = []string{"agent-paper-runtime-context.json", "qualified-single-day-paper-trial-runtime-context.json"}
var deploymentCandidatePattern = regexp.MustCompile(`^[A-Za-z0-9._-]{1,128}/[a-f0-9]{32}$`)
var deploymentStrategyID = regexp.MustCompile(`^[A-Za-z0-9_-]{1,128}$`)
var deploymentVersion = regexp.MustCompile(`^[0-9]+\.[0-9]+\.[0-9]+$`)

func NewDeployment(cfg Config) (*Deployment, error) {
	r, err := NewRecovery(cfg)
	if err != nil {
		return nil, err
	}
	cfg = r.cfg
	mirror := cfg.Configuration["runtime_state_dir"]
	if mirror == "" {
		mirror = "/var/lib/aiql"
	}
	systemd := cfg.Configuration["systemd_dir"]
	if systemd == "" {
		systemd = "/etc/systemd/system"
	}
	paper := filepath.Join(cfg.Root, "paper")
	return &Deployment{cfg: cfg, recovery: r, paper: paper, runtime: filepath.Join(paper, "runtime"), mirror: mirror, deployments: filepath.Join(cfg.Root, "deployments"), candidates: filepath.Join(cfg.Root, "candidates"), dailyCandidates: filepath.Join(cfg.Root, "daily-candidates"), pendingPath: filepath.Join(cfg.StateDir, "paper-switch.pending.json"), gate: r.gate, pointer: filepath.Join(cfg.Root, "deployments/paper.configuration"), selector: filepath.Join(cfg.Root, "paper-selector/current.json"), systemd: systemd, processStopped: deploymentProcessStopped, idleWait: 90 * time.Second, idlePoll: 2 * time.Second}, nil
}
func (d *Deployment) canonicalize() error {
	info, err := os.Lstat(d.paper)
	if err != nil {
		return unsafeDeployment("paper_storage_unavailable")
	}
	if info.Mode()&os.ModeSymlink == 0 {
		return nil
	}
	target, err := os.Readlink(d.paper)
	canonical := filepath.Join(d.cfg.Root, "operational")
	current, statErr := os.Lstat(canonical)
	if err != nil || statErr != nil || filepath.Clean(target) != canonical || !current.IsDir() || current.Mode()&os.ModeSymlink != 0 || d.runtime != filepath.Join(d.paper, "runtime") {
		return unsafeDeployment("paper_storage_alias_invalid")
	}
	d.paper, d.runtime = canonical, filepath.Join(canonical, "runtime")
	return nil
}
func deploymentRead(path string, maximum int64) ([]byte, error) {
	for current := path; ; current = filepath.Dir(current) {
		info, err := os.Lstat(current)
		if err != nil || info.Mode()&os.ModeSymlink != 0 {
			return nil, fail("paper_configuration_file_invalid")
		}
		parent := filepath.Dir(current)
		if parent == current {
			break
		}
	}
	raw, err := recoveryRead(path, maximum)
	if err != nil || len(raw) == 0 {
		return nil, fail("paper_configuration_file_invalid")
	}
	return raw, nil
}
func (d *Deployment) write(path string, raw []byte) error {
	for current := path; ; current = filepath.Dir(current) {
		info, err := os.Lstat(current)
		if err == nil && info.Mode()&os.ModeSymlink != 0 {
			return fail("paper_installation_symlink")
		}
		if err != nil && !errors.Is(err, os.ErrNotExist) {
			return fail("paper_installation_path_invalid")
		}
		if filepath.Dir(current) == current {
			break
		}
	}
	rootOwned := path == d.pendingPath || path == d.pointer || path == d.selector
	if rootOwned && runtime.GOOS == "windows" && recoveryExists(path) {
		_ = os.Chmod(path, 0600)
	}
	if err := repairWrite(path, raw); err != nil {
		return err
	}
	if rootOwned {
		mode := os.FileMode(0600)
		if path == d.pointer {
			mode = 0640
		}
		if path == d.selector {
			mode = 0440
		}
		if runtime.GOOS != "windows" && os.Geteuid() == 0 {
			if err := os.Chown(path, 0, 10001); err != nil {
				return fail("paper_installation_ownership_failed")
			}
		}
		if err := os.Chmod(path, mode); err != nil {
			return fail("paper_installation_ownership_failed")
		}
		return nil
	}
	if err := d.cfg.ShareFile(path); err != nil {
		return fail("paper_installation_ownership_failed")
	}
	return nil
}
func (d *Deployment) call(ctx context.Context, args []string, input []byte, code string, mutation bool) ([]byte, error) {
	if len(args) == 0 {
		return nil, fail(code)
	}
	if mutation && args[0] == "docker" {
		var err error
		args, err = d.beginMutation(ctx, args)
		if err != nil {
			return nil, err
		}
	}
	timeout := 240 * time.Second
	if mutation {
		timeout = 15 * time.Minute
	}
	command := Command{Name: args[0], Args: args[1:], Input: input, Timeout: timeout}
	if args[0] == d.cfg.Tools {
		command.Env = adapterEnvironment(d.cfg)
	}
	if files, ok := d.cfg.Locks.(interface{ Files() []*os.File }); ok {
		command.ExtraFiles = files.Files()
	}
	result, err := d.cfg.Runner.Run(ctx, command)
	if err != nil {
		if mutation {
			return nil, unsafeDeployment("paper_release_terminal_unknown")
		}
		return nil, fail(code)
	}
	if result.ExitCode != 0 {
		if mutation && args[0] == "docker" {
			return nil, unsafeDeployment("paper_release_terminal_unknown")
		}
		return nil, fail(code)
	}
	return bytes.TrimSpace(result.Stdout), nil
}
func (d *Deployment) object(ctx context.Context, args []string, input []byte, code string, mutation bool) (recoveryObject, error) {
	raw, err := d.call(ctx, args, input, code, mutation)
	if err != nil {
		return nil, err
	}
	value, err := recoveryJSON(raw)
	if err != nil {
		if mutation {
			return nil, unsafeDeployment("paper_release_terminal_unknown")
		}
		return nil, fail(code)
	}
	if mutation {
		status := recoveryString(value, "status")
		if status == "" || recoveryHas(args, "/opt/aiql/tools/ops/bin/ops.py") && (status != "ok" || len(recoveryMap(value["data"])) == 0) {
			return nil, unsafeDeployment("paper_release_terminal_unknown")
		}
		if err = d.finishMutation(); err != nil {
			return nil, err
		}
	}
	return value, nil
}
func (d *Deployment) ops(ctx context.Context, input []byte, args ...string) (recoveryObject, error) {
	base := []string{"docker", "exec", "-i", d.cfg.Paper, "/opt/venv/bin/python", "-B", "/opt/aiql/tools/ops/bin/ops.py", "--db", "/var/lib/aiql/runtime.sqlite3"}
	mutation := len(args) >= 2 && (args[0] == "release" && recoveryHas([]string{"create", "activate-experimental-paper"}, args[1]) || args[0] == "paper-trial" && recoveryHas([]string{"admit", "switch-event"}, args[1]))
	value, err := d.object(ctx, append(base, args...), input, "paper_ops_rejected", mutation)
	if err != nil {
		return nil, err
	}
	data := recoveryMap(value["data"])
	if value["status"] != "ok" || len(data) == 0 {
		return nil, fail("paper_ops_rejected")
	}
	return data, nil
}
func (d *Deployment) runtimeCall(ctx context.Context, group, action string, args ...string) (recoveryObject, error) {
	base := []string{"docker", "exec", d.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", group, action, "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3"}
	mutation := action == "activate" || action == "reconcile" || action == "rehearse-control" || action == "selection-source"
	return d.object(ctx, append(base, args...), nil, "paper_"+strings.ReplaceAll(action, "-", "_")+"_failed", mutation)
}
func (d *Deployment) unit(ctx context.Context, name string) (map[string]string, error) {
	states, err := d.recovery.units(ctx, []string{name})
	if err != nil {
		return nil, unsafeDeployment("paper_unit_state_unknown")
	}
	return states[name], nil
}
func deploymentTimerNames() []string {
	out := []string{}
	for _, unit := range recoveryAllTimers() {
		out = append(out, strings.TrimSuffix(unit, ".timer"))
	}
	return out
}
func deploymentTimerState(unit map[string]string) (recoveryObject, error) {
	if unit["LoadState"] == "not-found" && unit["ActiveState"] == "inactive" {
		return recoveryObject{"UnitFileState": "disabled", "ActiveState": "inactive"}, nil
	}
	state := recoveryObject{"UnitFileState": unit["UnitFileState"], "ActiveState": unit["ActiveState"]}
	if !(unit["UnitFileState"] == "enabled" && unit["ActiveState"] == "active") && !(unit["UnitFileState"] == "disabled" && unit["ActiveState"] == "inactive") {
		return nil, unsafeDeployment("paper_timer_state_partial")
	}
	return state, nil
}
func (d *Deployment) idle(ctx context.Context) error {
	for _, name := range recoveryServices {
		u, err := d.unit(ctx, name)
		if err != nil {
			return err
		}
		if !recoveryHas([]string{"inactive", "failed"}, u["ActiveState"]) || (u["Job"] != "" && u["Job"] != "0") {
			return unsafeDeployment("paper_service_running")
		}
	}
	return nil
}
func (d *Deployment) pause(ctx context.Context) error {
	states, err := d.recovery.units(ctx, recoveryAllTimers())
	if err != nil {
		return err
	}
	names := []string{}
	for _, unit := range recoveryAllTimers() {
		if states[unit]["LoadState"] != "not-found" {
			names = append(names, unit)
		}
	}
	if len(names) > 0 {
		if _, err = d.call(ctx, append([]string{"systemctl", "disable", "--now"}, names...), nil, "paper_pause_failed", false); err != nil {
			return err
		}
	}
	// Disabling a timer never interrupts an already-running oneshot tick.
	// Give it a bounded chance to finish before reporting it as running.
	for deadline := time.Now().Add(d.idleWait); ; {
		err = d.idle(ctx)
		if deploymentCode(err) != "paper_service_running" || !time.Now().Before(deadline) {
			break
		}
		select {
		case <-ctx.Done():
			return err
		case <-time.After(d.idlePoll):
		}
	}
	if err != nil {
		return err
	}
	for _, unit := range recoveryAllTimers() {
		state, err := d.unit(ctx, unit)
		if err != nil {
			return err
		}
		timer, err := deploymentTimerState(state)
		if err != nil || timer["ActiveState"] != "inactive" {
			return unsafeDeployment("paper_pause_unverified")
		}
	}
	return nil
}
func (d *Deployment) pending() (recoveryObject, error) {
	if !recoveryExists(d.pendingPath) {
		return nil, nil
	}
	raw, err := deploymentRead(d.pendingPath, 256*1024)
	if err != nil {
		return nil, err
	}
	return recoveryJSON(raw)
}
func (d *Deployment) savePending(value recoveryObject) error {
	if d.pendingWrite != nil {
		return d.pendingWrite(d.pendingPath, recoveryCanonical(value))
	}
	return d.write(d.pendingPath, recoveryCanonical(value))
}
func (d *Deployment) installer() (*Installer, error) {
	if d.installerFactory != nil {
		return d.installerFactory(d.cfg)
	}
	return NewInstaller(d.cfg)
}
func (d *Deployment) clearPending() error {
	remove := d.pendingRemove
	if remove == nil {
		remove = os.Remove
	}
	err := remove(d.pendingPath)
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		return fail("paper_pending_remove_failed")
	}
	return nil
}
func (d *Deployment) hold(ctx context.Context, review bool) error {
	var first error
	if recoveryExists(d.gate) {
		if _, err := d.recovery.gateObservation(); err != nil {
			first = err
		}
	} else {
		f, err := os.OpenFile(d.gate, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
		if err == nil {
			err = f.Close()
		}
		if err != nil {
			first = unsafeDeployment("paper_recovery_gate_failed")
		}
	}
	if err := d.pause(ctx); err != nil && first == nil {
		first = err
	}
	if review {
		if err := d.pauseReview(ctx); err != nil && first == nil {
			first = err
		}
	}
	return first
}
func (d *Deployment) reviewState(ctx context.Context) (recoveryObject, error) {
	unit, err := d.unit(ctx, repairReview)
	if err != nil {
		return nil, err
	}
	return deploymentTimerState(unit)
}
func (d *Deployment) pauseReview(ctx context.Context) error {
	_, err := d.call(ctx, []string{"systemctl", "disable", "--now", repairReview}, nil, "paper_review_pause_failed", false)
	if err != nil {
		return err
	}
	state, err := d.reviewState(ctx)
	if err != nil || state["UnitFileState"] != "disabled" || state["ActiveState"] != "inactive" {
		return unsafeDeployment("paper_review_pause_unverified")
	}
	return nil
}
func (d *Deployment) restoreReview(ctx context.Context, value any) error {
	state := recoveryMap(value)
	action := "disable"
	if state["UnitFileState"] == "enabled" && state["ActiveState"] == "active" {
		action = "enable"
	} else if state["UnitFileState"] != "disabled" || state["ActiveState"] != "inactive" {
		return unsafeDeployment("paper_review_saved_state_invalid")
	}
	if _, err := d.call(ctx, []string{"systemctl", action, "--now", repairReview}, nil, "paper_review_restore_failed", false); err != nil {
		return err
	}
	current, err := d.reviewState(ctx)
	if err != nil || !recoveryEqual(current, state) {
		return unsafeDeployment("paper_review_restore_unverified")
	}
	return nil
}
func (d *Deployment) verifyFlat(ctx context.Context) error {
	snapshot, err := d.recovery.snapshot(ctx)
	if err != nil || snapshot["safe_for_resume"] != true {
		return &deploymentUnsafe{code: "paper_broker_terminal_unknown", details: deploymentFlatDetails(snapshot, err)}
	}
	return nil
}

// requireFlatBeforePause refuses a deployment while a position or an
// active/unknown order exists, before any timer, Gate or pending mutation.
// The post-pause verifyFlat remains the authoritative unsafe check.
func (d *Deployment) requireFlatBeforePause(ctx context.Context) error {
	snapshot, err := d.recovery.snapshot(ctx)
	var failure *Failure
	if errors.As(err, &failure) {
		return failure
	}
	if err != nil {
		return fail("paper_flat_precheck_unavailable")
	}
	if snapshot["safe_for_resume"] != true {
		return &Failure{Code: "paper_not_flat_before_pause", Details: deploymentFlatDetails(snapshot, nil)}
	}
	return nil
}

// snapshotCountKeys are the account counts a Simulation snapshot reports.
var snapshotCountKeys = []string{"current_total_contracts", "position_count", "order_count", "active_order_count", "unknown_order_count"}

// deploymentFlatDetails keeps a failed flat check's snapshot classification or
// its counts, so a refusal says why without exposing Broker text.
func deploymentFlatDetails(snapshot recoveryObject, err error) map[string]any {
	if err != nil {
		var failure *Failure
		if !errors.As(err, &failure) {
			return map[string]any{"snapshot_error_code": "unknown"}
		}
		details := recoveryFailureDetails(recoveryObject(failure.Details))
		details["snapshot_error_code"] = failure.Code
		return details
	}
	details := map[string]any{}
	for _, key := range snapshotCountKeys {
		if value, ok := recoveryInt(snapshot[key]); ok {
			details[key] = value
		}
	}
	return details
}
func (d *Deployment) liveStopped(ctx context.Context) error {
	raw, err := d.call(ctx, []string{"docker", "inspect", "--format", "{{.State.Status}}", "aiql-live"}, nil, "paper_live_state_unknown", false)
	if err != nil || !recoveryHas([]string{"created", "exited"}, string(raw)) {
		return unsafeDeployment("paper_live_isolation_unknown")
	}
	return nil
}

// applyPaper is the Go owner of the retired bash apply-paper-image and
// apply-paper-configuration. Fixtures replace it to inject terminal outcomes.
var applyPaper = (*Deployment).applyPaperHost

// applyPaperHost proves a new image with the simulation account (the Broker is
// left serving it for the container created next), recreates the Paper
// container from the exact image or, for a configuration apply, from the same
// image with the saved FinMind state, and waits for it to be healthy. A
// deadline or cancellation, or any failure once the pointer has moved and the
// container is being replaced, leaves the generation unknown: hold, never roll
// back. A known failure before that point leaves the prior container in
// service, so the Broker goes back to the prior release (the probe left it on
// the candidate); when it cannot, the operation holds as well.
func (d *Deployment) applyPaperHost(ctx context.Context, image string, configurationOnly bool) error {
	prior, err := deploymentPointer(d.cfg, "paper")
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(ctx, 15*time.Minute)
	defer cancel()
	validated := false
	if !configurationOnly {
		_, err = validateShioaji(ctx, d.cfg, image, false)
		validated = err == nil
	}
	if err == nil {
		err = d.createContainer(ctx, "paper", image, configurationOnly)
	}
	if err == nil {
		err = d.waitHealthy(ctx, "paper")
	}
	if err == nil {
		return nil
	}
	// The prior container is still in service only while the pointer still
	// names the prior image; the probe left the Broker on the candidate.
	priorInService := func() bool {
		if !validated || prior == "" || prior == image {
			return false
		}
		current, pointerErr := deploymentPointer(d.cfg, "paper")
		return pointerErr == nil && current == prior
	}
	if ctx.Err() != nil {
		// The hold stands whatever happens here, but the prior container should
		// not keep running against the candidate gateway until the recovery.
		if priorInService() {
			restoreCtx, cancelRestore := context.WithTimeout(context.WithoutCancel(ctx), 3*time.Minute)
			defer cancelRestore()
			_, _ = hostBrokerInstall(restoreCtx, d.cfg, prior)
		}
		return unsafeDeployment("paper_release_terminal_unknown")
	}
	if deploymentUnsafeError(err) {
		return err
	}
	// A probe whose own Broker restore failed leaves the gateway in an unknown
	// state next to the running prior container: hold, never restore onto it.
	var failure *Failure
	if errors.As(err, &failure) && failure.Code == "shioaji_validation_restore_failed" {
		return unsafeDeployment("paper_release_terminal_unknown")
	}
	// A failed probe restores the Broker itself; a failure after it is ours.
	if validated && prior != "" && prior != image {
		if !priorInService() {
			return unsafeDeployment("paper_release_terminal_unknown")
		}
		restoreCtx, cancelRestore := context.WithTimeout(context.WithoutCancel(ctx), 3*time.Minute)
		defer cancelRestore()
		if _, restoreErr := hostBrokerInstall(restoreCtx, d.cfg, prior); restoreErr != nil {
			return unsafeDeployment("paper_release_terminal_unknown")
		}
		// The candidate's seeded automation and QA definitions go back to the
		// prior image's, which the prior container keeps reading.
		if seedErr := d.seedWorkspace(restoreCtx, "paper", prior); seedErr != nil {
			return unsafeDeployment("paper_release_terminal_unknown")
		}
	}
	return err
}
func (d *Deployment) release(ctx context.Context, image string) error {
	if !recoveryImage.MatchString(image) {
		return fail("paper_image_invalid")
	}
	if err := d.recordImageMutation(ctx, true); err != nil {
		return err
	}
	err := applyPaper(d, ctx, image, false)
	if err == nil {
		err = d.recordImageMutation(ctx, false)
	}
	if !deploymentUnsafeError(err) {
		if rememberErr := d.rememberInstalledUnits(); rememberErr != nil && err == nil {
			return rememberErr
		}
	}
	return err
}
func (d *Deployment) applyConfiguration(ctx context.Context) error {
	if err := d.recordImageMutation(ctx, true); err != nil {
		return err
	}
	image, err := deploymentPointer(d.cfg, "paper")
	if err != nil {
		return err
	}
	err = applyPaper(d, ctx, image, true)
	if err == nil {
		err = d.recordImageMutation(ctx, false)
	}
	if !deploymentUnsafeError(err) {
		if rememberErr := d.rememberInstalledUnits(); rememberErr != nil && err == nil {
			return rememberErr
		}
	}
	return err
}
func (d *Deployment) recordSwitch(ctx context.Context, result DeploymentResult) error {
	_, err := d.ops(ctx, recoveryCanonical(result), "paper-trial", "switch-event")
	return err
}
func (d *Deployment) lock(ctx context.Context) (Unlock, error) {
	return d.recovery.lock(ctx, "control.lock")
}

// snapshot captures the actual timer set, including the old three-timer
// Portfolio release. It never substitutes the new single timer for that set.
func (d *Deployment) snapshot(ctx context.Context, daily bool) (recoveryObject, error) {
	if err := d.canonicalize(); err != nil {
		return nil, err
	}
	raw, err := d.call(ctx, []string{"docker", "inspect", d.cfg.Paper, "aiql-live"}, nil, "paper_container_unknown", false)
	if err != nil {
		return nil, err
	}
	var containers []recoveryObject
	if json.Unmarshal(raw, &containers) != nil || len(containers) != 2 {
		return nil, unsafeDeployment("paper_container_unknown")
	}
	paper, live := containers[0], containers[1]
	state := recoveryMap(paper["State"])
	if state["Status"] != "running" || recoveryMap(state["Health"])["Status"] != "healthy" || !recoveryHas([]string{"created", "exited"}, recoveryString(recoveryMap(live["State"]), "Status")) {
		return nil, unsafeDeployment("paper_health_or_live_unknown")
	}
	imageRaw, err := deploymentRead(filepath.Join(d.deployments, "paper.current"), 4096)
	if err != nil {
		return nil, err
	}
	image := strings.TrimSpace(string(imageRaw))
	if !recoveryImage.MatchString(image) || paper["Image"] != image {
		return nil, unsafeDeployment("paper_image_mismatch")
	}
	broker, err := d.unit(ctx, "aiql-host-broker.service")
	if err != nil || broker["ActiveState"] != "active" {
		return nil, unsafeDeployment("paper_broker_unavailable")
	}
	if _, err = d.call(ctx, []string{"docker", "exec", d.cfg.Paper, "test", "-S", "/run/aiql-broker/broker.sock"}, nil, "paper_broker_unavailable", false); err != nil {
		return nil, unsafeDeployment("paper_broker_unavailable")
	}
	var configuration any
	expected := []deploymentMount{}
	if recoveryExists(d.pointer) {
		raw, err := deploymentRead(d.pointer, 128*1024)
		if err != nil {
			return nil, err
		}
		configuration = string(raw)
		pointer, err := recoveryJSON(raw)
		candidate := recoveryString(pointer, "candidate")
		if err != nil || !deploymentCandidatePattern.MatchString(candidate) {
			return nil, unsafeDeployment("paper_configuration_pointer_invalid")
		}
		dir := filepath.Join(d.candidates, filepath.FromSlash(candidate))
		requestRaw, err := deploymentRead(filepath.Join(dir, "request.json"), 128*1024)
		if err != nil || recoveryHash(requestRaw) != pointer["request_sha256"] {
			return nil, unsafeDeployment("paper_configuration_pointer_changed")
		}
		expected, err = d.configurationMounts(dir)
		if err != nil {
			return nil, err
		}
	}
	actual, finmind, err := deploymentInspectMounts(paper)
	if err != nil {
		return nil, err
	}
	if !deploymentMountsEqual(actual, expected) {
		return nil, unsafeDeployment("paper_configuration_mount_mismatch")
	}
	contexts := recoveryObject{}
	for _, name := range deploymentContexts {
		for _, dir := range []string{d.runtime, d.mirror} {
			path := filepath.Join(dir, name)
			var value any
			if recoveryExists(path) {
				raw, err := deploymentRead(path, 128*1024)
				if err != nil {
					return nil, err
				}
				value = base64.StdEncoding.EncodeToString(raw)
			}
			contexts[path] = value
		}
	}
	timers := recoveryObject{}
	active := false
	for _, name := range deploymentTimerNames() {
		unit, err := d.unit(ctx, name+".timer")
		if err != nil {
			return nil, err
		}
		timer, err := deploymentTimerState(unit)
		if err != nil {
			return nil, err
		}
		timers[name] = timer
		active = active || timer["ActiveState"] == "active"
	}
	result := recoveryObject{"image": image, "configuration": configuration, "contexts": contexts, "timers": timers, "paper_was_active": active, "finmind_mounted": finmind}
	if daily {
		var selector any
		if recoveryExists(d.selector) {
			raw, err := deploymentRead(d.selector, 32768)
			if err != nil {
				return nil, err
			}
			selector = base64.StdEncoding.EncodeToString(raw)
		}
		result["selector"] = selector
	}
	files, err := d.unitFiles()
	if err != nil {
		return nil, err
	}
	result["unit_files"] = files
	return result, nil
}

type deploymentMount struct{ Source, Target string }

func deploymentInspectMounts(paper recoveryObject) ([]deploymentMount, bool, error) {
	rows, ok := paper["Mounts"].([]any)
	if !ok {
		return nil, false, unsafeDeployment("paper_mounts_unknown")
	}
	out := []deploymentMount{}
	finmind := false
	for _, row := range rows {
		item := recoveryMap(row)
		source, target := recoveryString(item, "Source"), recoveryString(item, "Destination")
		if strings.HasPrefix(target, "/opt/aiql/strategies/") || strings.HasPrefix(target, "/opt/aiql/workspace/research/") || strings.HasPrefix(target, "/opt/aiql/workspace/validation/") {
			if item["RW"] != false {
				return nil, false, unsafeDeployment("paper_configuration_mount_writable")
			}
			out = append(out, deploymentMount{source, target})
		}
		if target == "/run/secrets/FINMIND_TOKEN" {
			if finmind || source != "/run/aiql-secrets/FINMIND_TOKEN" || item["RW"] != false {
				return nil, false, unsafeDeployment("paper_finmind_mount_invalid")
			}
			finmind = true
		}
	}
	return out, finmind, nil
}
func deploymentMountsEqual(a, b []deploymentMount) bool {
	less := func(v []deploymentMount) {
		sort.Slice(v, func(i, j int) bool {
			if v[i].Target == v[j].Target {
				return v[i].Source < v[j].Source
			}
			return v[i].Target < v[j].Target
		})
	}
	less(a)
	less(b)
	return reflect.DeepEqual(a, b)
}
func (d *Deployment) copyTree(source, destination string) error {
	if !recoveryExists(source) {
		return nil
	}
	return filepath.WalkDir(source, func(path string, entry fs.DirEntry, err error) error {
		if err != nil {
			return fail("paper_candidate_tree_invalid")
		}
		if entry.Type()&os.ModeSymlink != 0 {
			return fail("paper_candidate_symlink")
		}
		if entry.IsDir() {
			return nil
		}
		raw, err := deploymentRead(path, 4*1024*1024)
		if err != nil {
			return err
		}
		relative, err := filepath.Rel(source, path)
		if err != nil {
			return err
		}
		target := filepath.Join(destination, relative)
		if recoveryExists(target) {
			existing, err := deploymentRead(target, 4*1024*1024)
			if err != nil || !bytes.Equal(existing, raw) {
				return fail("paper_immutable_artifact_conflict")
			}
			return nil
		}
		return d.write(target, raw)
	})
}
