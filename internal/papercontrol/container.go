package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strconv"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// The Paper, Live and Development containers are created here from the exact
// local image (the Go owner of deploy_container in the bash host). Only the
// Paper container is started; Live stays a never-started skeleton and
// Development is started by its own callers. Nothing is pulled.

var containerWorkspaceMounts = []string{"data", "risk", "execution", "broker", "automation", "qa"}

// The Dashboard read API socket: the Paper container serves it in
// <paper>/read-api, and the Dashboard container mounts that directory
// read-only instead of the Runtime store.
const (
	paperReadAPIDirectory = "read-api"
	paperReadAPIMount     = "/run/aiql-read-api"
	paperReadAPISocket    = "dashboard.sock"
)

func containerName(cfg Config, environment string) (string, error) {
	switch environment {
	case "paper":
		return cfg.Paper, nil
	case "live", "development":
		return "aiql-" + environment, nil
	}
	return "", fail("paper_environment_invalid")
}

// createContainer rebuilds one environment's container from the exact image,
// writes the image pointer and, for Paper, starts the container. The caller
// owns the authorization (a release intent, or the bootstrap of an empty host).
func (d *Deployment) createContainer(ctx context.Context, environment, image string, configurationOnly bool) error {
	name, err := containerName(d.cfg, environment)
	if err != nil {
		return err
	}
	if !recoveryImage.MatchString(image) {
		return fail("paper_image_invalid")
	}
	base := filepath.Join(d.cfg.Root, environment)
	current := filepath.Join(d.deployments, environment+".current")
	currentImage, err := deploymentPointer(d.cfg, environment)
	if err != nil {
		return err
	}
	broker := newHostBroker(d.cfg)
	secretsDir := secretsRuntimeDirectory(d.cfg)
	if configurationOnly {
		if environment != "paper" || currentImage != image || !broker.active(ctx) {
			return fail("paper_configuration_apply_failed")
		}
	} else {
		if _, err := hostRun(ctx, d.cfg, "paper_image_missing", 30*time.Second, "docker", "image", "inspect", image); err != nil {
			return err
		}
		if err := d.seedWorkspace(ctx, environment, image); err != nil {
			return err
		}
	}
	// An installed environment keeps its canonical database. The Live skeleton
	// is never started, so it never has one: it is restaged without one only
	// while the host has no sign that it ran (liveSkeletonNeverRan). A Live
	// that once ran and has no database is refused, so no fresh database hides
	// the loss; what to do then is the Owner's decision.
	initialize := !recoveryExists(filepath.Join(base, "runtime", "runtime.sqlite3"))
	if initialize && currentImage != "" {
		if environment != "live" {
			return fail("paper_canonical_sqlite_missing")
		}
		if !d.liveSkeletonNeverRan(ctx, name, filepath.Join(base, "runtime", "runtime.sqlite3")) {
			return fail("live_skeleton_ran")
		}
	}
	mounts := []string{}
	finmind := filepath.Join(secretsDir, "FINMIND_TOKEN")
	if configurationOnly {
		snapshot, err := recoveryRead(filepath.Join(d.cfg.StateDir, "paper-switch.pending.json"), 1024*1024)
		if err != nil {
			return fail("paper_configuration_apply_failed")
		}
		saved, err := recoveryJSON(snapshot)
		mounted, ok := saved["finmind_mounted"].(bool)
		if err != nil || !ok {
			return fail("paper_configuration_apply_failed")
		}
		if mounted {
			if info, err := os.Lstat(finmind); err != nil || !info.Mode().IsRegular() {
				return fail("paper_configuration_apply_failed")
			}
			mounts = append(mounts, "--mount", "type=bind,source="+finmind+",target=/run/secrets/FINMIND_TOKEN,readonly")
		}
	} else if info, err := os.Lstat(finmind); environment != "live" && err == nil && info.Mode().IsRegular() && info.Size() > 0 {
		mounts = append(mounts, "--mount", "type=bind,source="+finmind+",target=/run/secrets/FINMIND_TOKEN,readonly")
	}
	containerEnvironment, restart, memory := environment, "no", "1200m"
	switch environment {
	case "paper":
		// 768m: the trading processes' 512m plus the Dashboard read API
		// (GOMEMLIMIT 192MiB), which runs here beside its store and is the
		// first process the kernel reclaims (cmd/quant-cloud-runtime/read_api.go).
		containerEnvironment, restart, memory = "operational", "unless-stopped", "768m"
		if !configurationOnly {
			if err := requireShioajiCopies(d.cfg); err != nil {
				return err
			}
			if _, err := hostBrokerInstall(ctx, d.cfg, image); err != nil {
				return err
			}
		}
		mounts = append(mounts, "--mount", "type=bind,source="+filepath.Dir(broker.socket)+",target=/run/aiql-broker,readonly")
		readAPI := filepath.Join(base, paperReadAPIDirectory)
		if err := ownedDirectory(base, readAPI, 0o750, runtimeImageUID, runtimeImageUID); err != nil {
			return fail("paper_read_api_storage_unavailable")
		}
		mounts = append(mounts, "--mount", "type=bind,source="+readAPI+",target="+paperReadAPIMount, "--env", "AIQL_READ_API_SOCKET="+paperReadAPIMount+"/"+paperReadAPISocket)
		selectorMount, err := d.selectorMount(base)
		if err != nil {
			return err
		}
		mounts = append(mounts, selectorMount...)
		configuration, err := d.paperConfigurationMounts()
		if err != nil {
			return err
		}
		for _, mount := range configuration {
			mounts = append(mounts, "--mount", "type=bind,source="+mount.Source+",target="+mount.Target+",readonly")
		}
	case "live":
		restart, memory = "no", "512m"
	}
	// The Live container about to be removed may be the only sign that Live
	// ran: record it before anything changes, as a Live database beside the
	// skeleton also is. A Live docker cannot account for is never removed.
	if environment == "live" {
		if err := d.recordLiveRan(ctx, name, filepath.Join(base, "runtime", "runtime.sqlite3")); err != nil {
			return err
		}
	}
	if currentImage != "" && currentImage != image {
		if err := writePointer(filepath.Join(d.deployments, environment+".previous"), currentImage); err != nil {
			return err
		}
	}
	if err := writePointer(current, image); err != nil {
		return err
	}
	// From here the pointer names the new image and the container is replaced:
	// a failed or cut command leaves the Paper generation unknown, which is a
	// hold for the formal recovery path, never a known failure a rollback acts on.
	hold := func(err error) error {
		if environment == "paper" {
			return unsafeDeployment("paper_release_terminal_unknown")
		}
		return err
	}
	if environment == "paper" {
		_, _ = hostRun(ctx, d.cfg, "paper_container_stop_failed", 60*time.Second, "docker", "stop", "-t", "20", name)
	}
	_, _ = hostRun(ctx, d.cfg, "paper_container_remove_failed", 60*time.Second, "docker", "rm", "-f", name)
	args := []string{"create", "--pull", "never", "--name", name, "--restart", restart, "--memory", memory, "--cpus", "1.5",
		"--security-opt", "no-new-privileges:true", "--cap-drop", "ALL",
		"--log-driver", "journald", "--log-opt", "tag=aiql-" + environment,
		"--env", "AIQL_ENVIRONMENT=" + containerEnvironment,
		"--env", "AIQL_INITIALIZE_DB=" + strconv.FormatBool(initialize),
		"--env", "AIQL_IMAGE_DIGEST=" + image,
		"--env", "AIQL_TRANSACTION_AUTHORITY=false",
		"--env", "AIQL_LIVE_EFFECT=none",
		"--mount", "type=bind,source=" + filepath.Join(base, "runtime") + ",target=/var/lib/aiql"}
	for _, dir := range containerWorkspaceMounts {
		args = append(args, "--mount", "type=bind,source="+filepath.Join(base, "workspace", dir)+",target=/opt/aiql/workspace/"+dir)
	}
	args = append(args, "--mount", "type=bind,source="+filepath.Join(base, "exports")+",target=/opt/aiql/workspace/exports")
	args = append(args, mounts...)
	args = append(args, image)
	if _, err := hostRun(ctx, d.cfg, "paper_container_create_failed", 2*time.Minute, "docker", args...); err != nil {
		return hold(err)
	}
	if environment == "paper" {
		if _, err := hostRun(ctx, d.cfg, "paper_container_start_failed", 2*time.Minute, "docker", "start", name); err != nil {
			return hold(err)
		}
		if err := os.WriteFile(filepath.Join(d.deployments, "paper.host-broker-required"), nil, 0o644); err != nil {
			return hold(fail("paper_container_start_failed"))
		}
		// A release that recreated and started Paper supersedes the Owner's
		// earlier `stop paper`. A record that cannot be removed is still
		// ignored by heal and the watchdog while this Paper runs.
		_ = os.Remove(ownerStoppedPath(d.cfg))
	}
	return nil
}

// liveRanMarker, in the host state directory, records that the Live skeleton
// once had a process: the watchdog writes it when it stops a running Live, and
// a restage writes it when docker reports the skeleton started. It is never
// removed by any program; only the Owner can judge that Live evidence is safe
// to give up.
const liveRanMarker = "live.ran"

func liveRanPath(cfg Config) string { return filepath.Join(cfg.StateDir, liveRanMarker) }

// recordLiveRan writes the Live-ran record when the existing Live container
// started at some point or a Live database exists; the skeleton never starts
// and never has one, so either means Live ran. A container docker lists but
// cannot inspect, a docker that does not answer, or a record that cannot be
// written refuses the restage, so no Live is removed unrecorded.
func (d *Deployment) recordLiveRan(ctx context.Context, name, database string) error {
	ran := recoveryExists(database)
	started, err := hostRun(ctx, d.cfg, "paper_live_state_unknown", 30*time.Second, "docker", "inspect", "--format", "{{.State.StartedAt}}", name)
	if err != nil {
		if present, presentErr := containerPresent(ctx, d.cfg, name); presentErr != nil || present {
			return fail("paper_live_state_unknown")
		}
	} else if len(started) == 0 || string(started) != "0001-01-01T00:00:00Z" {
		ran = true
	}
	if ran && !recoveryExists(liveRanPath(d.cfg)) {
		if err := os.WriteFile(liveRanPath(d.cfg), []byte("live ran before a restage\n"), 0o600); err != nil {
			return fail("live_ran_unrecorded")
		}
	}
	return nil
}

// liveSkeletonNeverRan says the Live skeleton never ran, as far as the host can
// tell: no record that it ran, the existing container never started (or docker
// says there is none), and no SQLite sidecar or event chain record lies beside
// the absent database. Anything else, including a docker that does not
// answer, counts as having run.
func (d *Deployment) liveSkeletonNeverRan(ctx context.Context, name, database string) bool {
	if recoveryExists(liveRanPath(d.cfg)) {
		return false
	}
	started, err := hostRun(ctx, d.cfg, "paper_live_state_unknown", 30*time.Second, "docker", "inspect", "--format", "{{.State.StartedAt}}", name)
	if err != nil {
		if present, presentErr := containerPresent(ctx, d.cfg, name); presentErr != nil || present {
			return false
		}
	} else if string(started) != "0001-01-01T00:00:00Z" {
		_ = os.WriteFile(liveRanPath(d.cfg), append(started, '\n'), 0o600)
		return false
	}
	for _, path := range []string{database + "-wal", database + "-shm", database + "-journal", opsruntime.ChainMarkPath(database), opsruntime.ChainInvalidPath(database)} {
		if _, err := os.Lstat(path); !os.IsNotExist(err) {
			return false
		}
	}
	return true
}

// seedWorkspace copies the image's workspace into the environment's persistent
// workspace: the state directories once, the Repository automation and QA
// definitions on every release (they are immutable release inputs), keeping
// runtime-only children such as the agent-paper inbox.
func (d *Deployment) seedWorkspace(ctx context.Context, environment, image string) error {
	base := filepath.Join(d.cfg.Root, environment)
	seed := "aiql-seed-" + environment
	_, _ = hostRun(ctx, d.cfg, "paper_workspace_seed_failed", 30*time.Second, "docker", "rm", "-f", seed)
	if _, err := hostRun(ctx, d.cfg, "paper_workspace_seed_failed", 60*time.Second, "docker", "create", "--pull", "never", "--name", seed, image, "true"); err != nil {
		return err
	}
	defer func() {
		cleanupCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), time.Minute)
		defer cancel()
		_, _ = hostRun(cleanupCtx, d.cfg, "paper_workspace_seed_failed", 30*time.Second, "docker", "rm", "-f", seed)
	}()
	marker := filepath.Join(base, "workspace", ".seeded-from-image")
	if !recoveryExists(marker) {
		for _, dir := range []string{"risk", "execution", "broker", "automation"} {
			target := filepath.Join(base, "workspace", dir)
			if err := os.MkdirAll(target, 0o755); err != nil {
				return fail("paper_workspace_seed_failed")
			}
			_, _ = hostRun(ctx, d.cfg, "paper_workspace_seed_failed", 2*time.Minute, "docker", "cp", seed+":/opt/aiql/workspace/"+dir+"/.", target+"/")
		}
		if err := os.WriteFile(marker, nil, 0o644); err != nil {
			return fail("paper_workspace_seed_failed")
		}
	}
	for _, dir := range []string{"automation", "qa"} {
		target := filepath.Join(base, "workspace", dir)
		if err := os.MkdirAll(target, 0o755); err != nil {
			return fail("paper_workspace_seed_failed")
		}
		_, err := hostRun(ctx, d.cfg, "paper_workspace_seed_failed", 2*time.Minute, "docker", "cp", seed+":/opt/aiql/workspace/"+dir+"/.", target+"/")
		if err != nil && dir == "automation" {
			return err
		}
	}
	if _, err := hostRun(ctx, d.cfg, "paper_workspace_seed_failed", 2*time.Minute, "chown", "-R", "10001:10001", filepath.Join(base, "workspace")); err != nil {
		return err
	}
	return nil
}

// selectorMount publishes the Repository selector once and mounts it read-only
// for Paper; an existing selector directory must hold a selector.
func (d *Deployment) selectorMount(base string) ([]string, error) {
	directory := filepath.Join(d.cfg.Root, "paper-selector")
	current := filepath.Join(directory, "current.json")
	source := filepath.Join(base, "workspace", "automation", "selector", "paper-selector-2.0.0.json")
	if info, err := os.Lstat(source); err == nil && info.Mode().IsRegular() && !recoveryExists(current) {
		raw, err := recoveryRead(source, 1024*1024)
		if err != nil {
			return nil, fail("paper_selector_binding_invalid")
		}
		if err := ownedDirectory(d.cfg.Root, directory, 0o750, 0, runtimeImageUID); err != nil {
			return nil, fail("paper_selector_binding_invalid")
		}
		if err := writeOwned(current, raw, 0o440, 0, runtimeImageUID); err != nil {
			return nil, fail("paper_selector_binding_invalid")
		}
	}
	if !recoveryExists(directory) {
		return nil, nil
	}
	if info, err := os.Lstat(current); err != nil || !info.Mode().IsRegular() || info.Size() == 0 {
		return nil, fail("paper_selector_binding_invalid")
	}
	return []string{"--mount", "type=bind,source=" + directory + ",target=/opt/aiql/.paper-selector,readonly"}, nil
}

// paperConfigurationMounts derives the read-only configuration mounts from the
// configuration pointer and its candidate, the same way the release path
// verifies a running container.
func (d *Deployment) paperConfigurationMounts() ([]deploymentMount, error) {
	info, err := os.Lstat(d.pointer)
	if err != nil {
		return nil, nil
	}
	if info.Mode()&os.ModeSymlink != 0 {
		return nil, fail("paper_configuration_pointer_invalid")
	}
	raw, err := deploymentRead(d.pointer, 128*1024)
	if err != nil {
		return nil, err
	}
	pointer, err := recoveryJSON(raw)
	candidate := recoveryString(pointer, "candidate")
	if err != nil || !deploymentCandidatePattern.MatchString(candidate) || !recoverySHA.MatchString(recoveryString(pointer, "request_sha256")) {
		return nil, fail("paper_configuration_pointer_invalid")
	}
	directory := filepath.Join(d.candidates, filepath.FromSlash(candidate))
	request, err := deploymentRead(filepath.Join(directory, "request.json"), 128*1024)
	if err != nil || recoveryHash(request) != pointer["request_sha256"] {
		return nil, fail("paper_configuration_pointer_changed")
	}
	return d.configurationMounts(directory)
}

// waitHealthy waits (two minutes, bounded) until the container reports a
// healthy running state and, for Paper, the Host Broker listens.
func (d *Deployment) waitHealthy(ctx context.Context, environment string) error {
	name, err := containerName(d.cfg, environment)
	if err != nil {
		return err
	}
	broker := newHostBroker(d.cfg)
	for attempt := 0; attempt < 24; attempt++ {
		state, err := hostRun(ctx, d.cfg, "paper_container_unknown", 30*time.Second, "docker", "inspect", "--format", "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}", name)
		if err == nil && string(state) == "running healthy" && (environment != "paper" || broker.active(ctx)) {
			return nil
		}
		if err := hostSleep(ctx, 5*time.Second); err != nil {
			break
		}
	}
	return fail("paper_container_unhealthy")
}

func writePointer(path, image string) error {
	temporary := path + ".tmp"
	if err := os.WriteFile(temporary, []byte(image+"\n"), 0o644); err != nil {
		return fail("paper_pointer_write_failed")
	}
	if err := os.Rename(temporary, path); err != nil {
		_ = os.Remove(temporary)
		return fail("paper_pointer_write_failed")
	}
	return nil
}
