package papercontrol

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

// A bare Linux host becomes a Paper host in two Go steps, both run by the Owner
// as root (decision 2026-10-22, choice 8). `bootstrap-host` prepares the
// accounts and the directory layout the control bundle installer needs;
// `bootstrap`, after `install-control`, turns one exact local image into the
// running Paper container, the never-started Live skeleton and the pointers.
// Trading timers stay disabled: `migrate-daily` and `activate-daily` enable
// them as they always did.

var hostPrivileged = func() bool { return os.Geteuid() == 0 }

const (
	runtimeGroup = "aiql-runtime"
	brokerUser   = "aiql-broker"
	brokerUID    = 10002
)

// BootstrapHost creates the aiql-runtime group (10001), the aiql-broker account
// (10002) and the directory layout with its ownership. It is idempotent and
// changes no container, unit, secret or pointer.
func BootstrapHost(ctx context.Context, cfg Config) (map[string]any, error) {
	if !hostPrivileged() {
		return nil, fail("bootstrap_root_required")
	}
	// The Host Broker venv installs offline from the image's wheelhouse, which
	// carries PyYAML for CPython 3.9 through 3.13 only, and needs the venv and
	// ensurepip modules (a separate python3-venv package on Debian and Ubuntu).
	// The probes run in order so a missing tool is named before its version.
	for _, probe := range []struct {
		code    string
		command []string
	}{
		{"bootstrap_docker_unavailable", []string{"docker", "version", "--format", "{{.Server.Version}}"}},
		{"bootstrap_systemd_unavailable", []string{"systemctl", "--version"}},
		{"bootstrap_python_unavailable", []string{"python3", "--version"}},
		// Isolated mode: root never imports a venv.py from the caller's directory.
		{"bootstrap_python_version_unsupported", []string{"python3", "-I", "-c", "import sys; raise SystemExit(0 if (3, 9) <= sys.version_info[:2] <= (3, 13) else 1)"}},
		{"bootstrap_python_venv_unavailable", []string{"python3", "-I", "-c", "import ensurepip, venv"}},
	} {
		if _, err := hostRun(ctx, cfg, probe.code, 30*time.Second, probe.command[0], probe.command[1:]...); err != nil {
			return nil, err
		}
	}
	// A host that already runs Paper is never re-laid out: its ownership and
	// modes belong to the running installation.
	if current, err := deploymentPointer(cfg, "paper"); err != nil || current != "" {
		return nil, fail("bootstrap_already_installed")
	}
	existing, err := hostRun(ctx, cfg, "paper_container_unknown", 30*time.Second, "docker", "ps", "-a", "--filter", "name=^/"+cfg.Paper+"$", "--format", "{{.Names}}")
	if err != nil {
		return nil, err
	}
	if len(existing) != 0 {
		return nil, fail("bootstrap_already_installed")
	}
	accounts := []string{}
	if _, err := hostRun(ctx, cfg, "bootstrap_accounts_failed", 30*time.Second, "getent", "group", runtimeGroup); err != nil {
		if _, err := hostRun(ctx, cfg, "bootstrap_accounts_failed", 60*time.Second, "groupadd", "--gid", strconv.Itoa(runtimeImageUID), runtimeGroup); err != nil {
			return nil, err
		}
		accounts = append(accounts, runtimeGroup)
	}
	if _, err := hostRun(ctx, cfg, "bootstrap_accounts_failed", 30*time.Second, "getent", "group", brokerUser); err != nil {
		if _, err := hostRun(ctx, cfg, "bootstrap_accounts_failed", 60*time.Second, "groupadd", "--gid", strconv.Itoa(brokerUID), brokerUser); err != nil {
			return nil, err
		}
		accounts = append(accounts, brokerUser+" group")
	}
	brokerHome := cfg.Configuration["broker_home"]
	if brokerHome == "" {
		brokerHome = "/var/lib/aiql-broker"
	}
	if _, err := hostRun(ctx, cfg, "bootstrap_accounts_failed", 30*time.Second, "id", brokerUser); err != nil {
		if _, err := hostRun(ctx, cfg, "bootstrap_accounts_failed", 60*time.Second, "useradd", "--uid", strconv.Itoa(brokerUID), "--gid", brokerUser, "--groups", runtimeGroup, "--home-dir", brokerHome, "--shell", "/sbin/nologin", "--system", brokerUser); err != nil {
			return nil, err
		}
		accounts = append(accounts, brokerUser+" user")
	}
	uid, brokerGID, err := secretsLookup(brokerUser)
	if err != nil {
		return nil, fail("bootstrap_accounts_failed")
	}
	// The decision fixes the Broker account at uid 10002; a pre-existing account
	// under another uid would make the 0700 SDK home somebody else's.
	if uid != brokerUID {
		return nil, fail("bootstrap_broker_account_mismatch")
	}
	type directory struct {
		path     string
		mode     os.FileMode
		uid, gid int
	}
	broker := newHostBroker(cfg)
	directories := []directory{
		{cfg.Root, 0o755, 0, 0},
		{filepath.Join(cfg.Root, "deployments"), 0o700, 0, 0},
		{cfg.StateDir, 0o710, 0, brokerGID},
		{brokerHome, 0o700, brokerUID, brokerGID},
		{broker.releases, 0o755, 0, 0},
	}
	for _, environment := range []string{"paper", "live", "development"} {
		base := filepath.Join(cfg.Root, environment)
		directories = append(directories, directory{base, 0o755, runtimeImageUID, runtimeImageUID}, directory{filepath.Join(base, "runtime"), 0o755, runtimeImageUID, runtimeImageUID}, directory{filepath.Join(base, "exports"), 0o755, runtimeImageUID, runtimeImageUID})
		for _, name := range containerWorkspaceMounts {
			directories = append(directories, directory{filepath.Join(base, "workspace", name), 0o755, runtimeImageUID, runtimeImageUID})
		}
	}
	for _, item := range directories {
		if info, err := os.Lstat(item.path); err == nil && (!info.IsDir() || info.Mode()&os.ModeSymlink != 0) {
			return nil, fail("bootstrap_directory_invalid")
		}
		if err := os.MkdirAll(item.path, item.mode); err != nil {
			return nil, fail("bootstrap_directory_failed")
		}
		if err := os.Chmod(item.path, item.mode); err != nil {
			return nil, fail("bootstrap_directory_failed")
		}
		if err := hostChown(item.path, item.uid, item.gid); err != nil {
			return nil, fail("bootstrap_directory_failed")
		}
	}
	// The gateway writes Paper workspace files as aiql-broker through the
	// aiql-runtime group, exactly as it did on the previous host.
	paper := filepath.Join(cfg.Root, "paper")
	for _, step := range [][]string{{"chgrp", "-R", runtimeGroup, paper}, {"chmod", "-R", "g+rwX", paper}} {
		if _, err := hostRun(ctx, cfg, "bootstrap_directory_failed", 2*time.Minute, step[0], step[1:]...); err != nil {
			return nil, err
		}
	}
	return map[string]any{"status": "host_prepared", "accounts_created": accounts, "directories": len(directories), "transaction_authority": false, "live_effect": "none"}, nil
}

// Bootstrap installs the first Paper runtime on a prepared host with an
// installed control bundle: tmpfs secrets, the Host Broker from the image, the
// Shioaji simulation validation, the Paper container (started), the Live
// skeleton (created, never started), the pointers and, when given, the first
// daily Context. A host that already has a Paper pointer or container is
// refused: later images go through the release path.
func Bootstrap(ctx context.Context, cfg Config, image, initialContext string) (result map[string]any, err error) {
	if !hostPrivileged() {
		return nil, fail("bootstrap_root_required")
	}
	if !recoveryImage.MatchString(image) {
		return nil, fail("paper_image_invalid")
	}
	systemd := cfg.Configuration["systemd_dir"]
	if systemd == "" {
		systemd = "/etc/systemd/system"
	}
	if !recoveryExists(filepath.Join(systemd, hostBrokerUnit)) {
		return nil, fail("bootstrap_control_not_installed")
	}
	d, err := NewDeployment(cfg)
	if err != nil {
		return nil, err
	}
	if recoveryExists(filepath.Join(d.deployments, "paper.current")) {
		return nil, fail("bootstrap_already_installed")
	}
	existing, err := hostRun(ctx, cfg, "paper_container_unknown", 30*time.Second, "docker", "ps", "-a", "--filter", "name=^/"+cfg.Paper+"$", "--format", "{{.Names}}")
	if err != nil {
		return nil, err
	}
	if len(existing) != 0 {
		return nil, fail("bootstrap_already_installed")
	}
	var contextRaw []byte
	if initialContext != "" {
		contextRaw, err = recoveryRead(initialContext, 128*1024)
		if err != nil {
			return nil, fail("bootstrap_context_invalid")
		}
		now := time.Now()
		if cfg.Now != nil {
			now = cfg.Now()
		}
		if err := bootstrapContextValid(contextRaw, image, now); err != nil {
			return nil, err
		}
	}
	contextPath := filepath.Join(d.runtime, deploymentContexts[0])
	contextState := "absent"
	// A workspace the Owner restored onto this host keeps its seed marker: only
	// a marker this attempt wrote is removed again, so a retry never re-copies
	// the image's state directories over restored files.
	seedMarker := filepath.Join(cfg.Root, "paper", "workspace", ".seeded-from-image")
	seedMarkerExisted := recoveryExists(seedMarker)
	// Everything below runs on a host that had no Paper, so a failure gives the
	// host back as empty: the containers, pointers and Context of this attempt
	// go, the Broker stops as it would after a probe on an empty host, and the
	// Owner can run bootstrap again. The tmpfs secrets and the extracted Broker
	// release stay; they are harmless without a container.
	defer func() {
		if err == nil {
			return
		}
		cleanupCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 3*time.Minute)
		defer cancel()
		for _, name := range []string{cfg.Paper, "aiql-live"} {
			_, _ = hostRun(cleanupCtx, cfg, "bootstrap_cleanup_failed", 60*time.Second, "docker", "rm", "-f", name)
		}
		for _, name := range []string{"paper.current", "paper.previous", "live.current", "live.previous", "paper.host-broker-required"} {
			_ = os.Remove(filepath.Join(d.deployments, name))
		}
		if contextState == "installed" {
			_ = os.Remove(contextPath)
		}
		if !seedMarkerExisted {
			_ = os.Remove(seedMarker)
		}
		_, _ = hostRun(cleanupCtx, cfg, "bootstrap_cleanup_failed", 60*time.Second, "systemctl", "stop", hostBrokerUnit)
		// Bootstrap leaves no pending operation and no Gate behind, so a lost
		// container is reported as its own failure, not as a held release.
		if deploymentUnsafeError(err) {
			err = fail("bootstrap_container_failed")
		}
	}()
	secrets, err := RefreshSecrets(cfg)
	if err != nil {
		return nil, err
	}
	// The probe installs the Host Broker from the image and, with no prior
	// release to restore, leaves it serving for the Paper container.
	validation, err := validateShioaji(ctx, cfg, image, false)
	if err != nil {
		return nil, err
	}
	if contextRaw != nil {
		if recoveryExists(contextPath) {
			return nil, fail("bootstrap_already_installed")
		}
		if err := ownedDirectory(filepath.Join(cfg.Root, "paper"), d.runtime, 0o755, runtimeImageUID, runtimeImageUID); err != nil {
			return nil, fail("bootstrap_context_invalid")
		}
		if err := writeOwned(contextPath, contextRaw, 0o640, runtimeImageUID, runtimeImageUID); err != nil {
			return nil, fail("bootstrap_context_invalid")
		}
		contextState = "installed"
	}
	if err = d.createContainer(ctx, "paper", image, false); err != nil {
		return nil, err
	}
	if err = d.waitHealthy(ctx, "paper"); err != nil {
		return nil, err
	}
	if err = d.createContainer(ctx, "live", image, false); err != nil {
		return nil, err
	}
	state, err := hostRun(ctx, cfg, "paper_live_state_unknown", 30*time.Second, "docker", "inspect", "--format", "{{.State.Status}}", "aiql-live")
	if err != nil || !recoveryHas([]string{"created", "exited"}, string(state)) {
		return nil, fail("paper_live_isolation_unknown")
	}
	return map[string]any{"status": "bootstrapped", "image": image, "paper_container": cfg.Paper, "live_skeleton": string(state), "shioaji_version": validation["shioaji_version"], "secrets": secrets["secrets"], "initial_context": contextState, "timers": "disabled", "transaction_authority": false, "live_effect": "none"}, nil
}

// bootstrapContextValid is the host's pre-flight of the first daily Context:
// the structural checks the Runtime's own loader applies (schema, scope, the
// exact image, the validity window), so an obviously wrong file never reaches
// the container. The Repository bindings (decision, plan and roster digests)
// are verified by the Runtime inside the container, which stays authoritative.
// The Owner authors the file from the versioned Repository decision, never
// this program.
func bootstrapContextValid(raw []byte, image string, now time.Time) error {
	if len(raw) == 0 || len(raw) > 128*1024 || bytes.HasPrefix(raw, []byte{0xef, 0xbb, 0xbf}) || bytes.IndexByte(raw, 0) >= 0 {
		return fail("bootstrap_context_invalid")
	}
	var value agentpaper.DailyRuntimeContext
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&value) != nil {
		return fail("bootstrap_context_invalid")
	}
	var extra any
	if decoder.Decode(&extra) != io.EOF {
		return fail("bootstrap_context_invalid")
	}
	if value.SchemaVersion != 1 || value.ContextID != "paper-daily-selection" || !repairIdent.MatchString(value.TaskID) || value.Mode != "paper" || value.Status != "active" || value.Product != "TMF" || value.ExecutionSession != "day" || value.MaximumTotalContracts != 1 || value.MaximumPlannedLossTWD != 4000 || !value.Simulation || value.LiveEffect != "none" || !repairIdent.MatchString(value.OperationalReleaseID) || value.ExactImageDigest != image || value.NotBefore.IsZero() || !value.NotBefore.Before(value.ExpiresAt) || !now.Before(value.ExpiresAt) {
		return fail("bootstrap_context_invalid")
	}
	return nil
}
