package papercontrol

import (
	"bufio"
	"bytes"
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// The Host Broker gateway runs on the host as aiql-broker and holds the only
// Shioaji session that can query the account or send an order (the strategy
// bots' read-only market data session is a separate service, see bots.go). Its
// code, tools and workspace are copied out of the exact local Runtime image, so
// the Broker always matches the Paper container it serves. This is the Go owner
// of what the CloudFormation template used to write as
// /usr/local/bin/aiql-install-host-broker.
const hostBrokerUnit = "aiql-host-broker.service"

// Test seams: the listening probe reads /proc/net/unix, the waits sleep, and
// ownership changes need root.
var (
	hostBrokerListening = brokerListening
	hostBrokerInstall   = InstallHostBroker
	hostChown           = os.Lchown
	hostSleep           = func(ctx context.Context, d time.Duration) error {
		timer := time.NewTimer(d)
		defer timer.Stop()
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-timer.C:
			return nil
		}
	}
)

// deploymentPointer reads one environment's current image pointer. Only a
// missing file means "no image"; anything else unreadable, or not an exact
// image, fails closed so no caller mistakes a damaged host for an empty one.
func deploymentPointer(cfg Config, environment string) (string, error) {
	path := filepath.Join(cfg.Root, "deployments", environment+".current")
	info, err := os.Lstat(path)
	if errors.Is(err, os.ErrNotExist) {
		return "", nil
	}
	if err != nil || !info.Mode().IsRegular() {
		return "", fail("paper_pointer_unreadable")
	}
	raw, err := readBounded(path, 4096)
	if err != nil {
		return "", fail("paper_pointer_unreadable")
	}
	image := strings.TrimSpace(string(raw))
	if !recoveryImage.MatchString(image) {
		return "", fail("paper_image_invalid")
	}
	return image, nil
}

// hostBrokerCommand is the Owner's `install-host-broker <image>`. The Broker
// must match the Paper container it serves, so with a Paper pointer present
// only that image is accepted. It holds the control lock like a release and
// waits for the tick lock so no Broker call in flight is cut.
func (c *Controller) hostBrokerCommand(ctx context.Context, image string) (map[string]any, error) {
	if !recoveryImage.MatchString(image) {
		return nil, fail("paper_image_invalid")
	}
	control, err := c.recovery.lock(ctx, "control.lock")
	if err != nil {
		return nil, err
	}
	defer control()
	current, err := deploymentPointer(c.cfg, "paper")
	if err != nil {
		return nil, err
	}
	if current != "" && current != image {
		return nil, fail("host_broker_image_mismatch")
	}
	unlock, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "portfolio-runtime.lock"), 10*time.Second)
	if err != nil {
		return nil, err
	}
	defer unlock()
	return hostBrokerInstall(ctx, c.cfg, image)
}

type hostBroker struct {
	cfg                       Config
	releases, current, socket string
}

func newHostBroker(cfg Config) hostBroker {
	base := cfg.Configuration["host_broker_dir"]
	if base == "" {
		base = "/opt/aiql/host-broker"
	}
	socket := cfg.Configuration["broker_socket"]
	if socket == "" {
		socket = "/run/aiql-broker/broker.sock"
	}
	return hostBroker{cfg: cfg, releases: filepath.Join(base, "releases"), current: filepath.Join(base, "current"), socket: socket}
}

// hostRun runs one fixed host command and maps any failure to one public code.
// The child never inherits the owned trading locks and its output is returned
// trimmed, never logged here.
func hostRun(ctx context.Context, cfg Config, code string, timeout time.Duration, name string, args ...string) ([]byte, error) {
	result, err := cfg.Runner.Run(ctx, Command{Name: name, Args: args, Timeout: timeout, ExtraFiles: []*os.File{}})
	if err != nil || result.ExitCode != 0 {
		return nil, fail(code)
	}
	return bytes.TrimSpace(result.Stdout), nil
}

// requireLocalImage accepts only an exact local image ID that carries the
// expected component label; a local image is never pulled.
func requireLocalImage(ctx context.Context, cfg Config, image, component string) error {
	if !recoveryImage.MatchString(image) {
		return fail("paper_image_invalid")
	}
	label, err := hostRun(ctx, cfg, "paper_image_missing", 30*time.Second, "docker", "image", "inspect", "--format", `{{index .Config.Labels "org.aiql.component"}}`, image)
	if err != nil {
		return err
	}
	if string(label) != component {
		return fail("paper_image_component_mismatch")
	}
	return nil
}

// InstallHostBroker extracts the gateway, its tools and workspace from the exact
// local image into a release directory named by the image ID, builds the venv
// from the image's wheelhouse, points `current` at the release and restarts the
// service until its socket listens. A release already extracted is reused, and
// a service already serving it is left alone.
func InstallHostBroker(ctx context.Context, cfg Config, image string) (map[string]any, error) {
	if err := requireLocalImage(ctx, cfg, image, "runtime"); err != nil {
		return nil, err
	}
	b := newHostBroker(cfg)
	hex := strings.TrimPrefix(image, "sha256:")
	release := filepath.Join(b.releases, hex)
	reused := true
	if info, err := os.Lstat(filepath.Join(release, "gateway.py")); err != nil || !info.Mode().IsRegular() {
		reused = false
		if err := b.extract(ctx, image, hex, release); err != nil {
			return nil, err
		}
	}
	if err := os.Chmod(release, 0o755); err != nil {
		return nil, fail("host_broker_install_failed")
	}
	result := map[string]any{"status": "host_broker_installed", "image": image, "release_dir": release, "reused": reused, "restarted": true, "transaction_authority": false, "live_effect": "none"}
	if target, err := os.Readlink(b.current); err == nil && target == release && b.active(ctx) {
		result["restarted"] = false
		return result, nil
	}
	staged := b.current + ".new"
	_ = os.Remove(staged)
	if err := os.Symlink(release, staged); err != nil {
		return nil, fail("host_broker_install_failed")
	}
	if err := os.Rename(staged, b.current); err != nil {
		_ = os.Remove(staged)
		return nil, fail("host_broker_install_failed")
	}
	for _, args := range [][]string{{"daemon-reload"}, {"enable", hostBrokerUnit}, {"restart", hostBrokerUnit}} {
		if _, err := hostRun(ctx, cfg, "host_broker_service_failed", 60*time.Second, "systemctl", args...); err != nil {
			return nil, err
		}
	}
	if err := b.waitListening(ctx, 30); err != nil {
		return nil, err
	}
	return result, nil
}

func (b hostBroker) extract(ctx context.Context, image, hex, release string) error {
	if err := os.MkdirAll(b.releases, 0o755); err != nil {
		return fail("host_broker_install_failed")
	}
	staging, err := os.MkdirTemp(b.releases, ".staging-")
	if err != nil {
		return fail("host_broker_install_failed")
	}
	container := "aiql-host-broker-extract-" + hex[:12]
	cleanup := func() {
		// A cancelled request still removes its helper container and staging.
		cleanupCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), time.Minute)
		defer cancel()
		_, _ = hostRun(cleanupCtx, b.cfg, "host_broker_install_failed", 30*time.Second, "docker", "rm", "-f", container)
		_ = os.RemoveAll(staging)
	}
	_, _ = hostRun(ctx, b.cfg, "host_broker_install_failed", 30*time.Second, "docker", "rm", "-f", container)
	steps := [][]string{
		{"docker", "create", "--pull", "never", "--name", container, image, "true"},
		{"docker", "cp", container + ":/opt/aiql/host-broker/.", staging + "/"},
		{"docker", "cp", container + ":/opt/aiql/tools", filepath.Join(staging, "tools")},
		{"docker", "cp", container + ":/opt/aiql/workspace", filepath.Join(staging, "workspace")},
		{"docker", "rm", "-f", container},
		// Isolated mode: root never imports a venv.py from the caller's directory.
		{"python3", "-I", "-m", "venv", filepath.Join(staging, "venv")},
		{filepath.Join(staging, "venv", "bin", "pip"), "install", "--disable-pip-version-check", "--no-index", "--find-links", filepath.Join(staging, "wheelhouse"), "--requirement", filepath.Join(staging, "requirements.txt")},
		{"chown", "-R", "root:root", staging},
	}
	for _, step := range steps {
		if _, err := hostRun(ctx, b.cfg, "host_broker_install_failed", 10*time.Minute, step[0], step[1:]...); err != nil {
			cleanup()
			return err
		}
	}
	if err := os.Chmod(filepath.Join(staging, "gateway.py"), 0o755); err != nil {
		cleanup()
		return fail("host_broker_install_failed")
	}
	if err := os.Rename(staging, release); err != nil {
		cleanup()
		return fail("host_broker_install_failed")
	}
	return nil
}

// active is the health the callers wait for: the unit is active and the
// socket is a listener, not a stale file.
func (b hostBroker) active(ctx context.Context) bool {
	if _, err := hostRun(ctx, b.cfg, "host_broker_service_failed", 10*time.Second, "systemctl", "is-active", "--quiet", hostBrokerUnit); err != nil {
		return false
	}
	return hostBrokerListening(b.socket)
}

func (b hostBroker) waitListening(ctx context.Context, seconds int) error {
	for attempt := 0; attempt < seconds; attempt++ {
		if hostBrokerListening(b.socket) {
			return nil
		}
		if err := hostSleep(ctx, time.Second); err != nil {
			return fail("host_broker_socket_unavailable")
		}
	}
	if hostBrokerListening(b.socket) {
		return nil
	}
	return fail("host_broker_socket_unavailable")
}

// brokerListening tells a listening gateway from a stale socket file:
// /proc/net/unix flags a listening Unix socket with 00010000, also one whose
// accept queue is full, without opening a connection the single-threaded
// gateway would have to serve.
func brokerListening(socket string) bool {
	info, err := os.Lstat(socket)
	if err != nil || info.Mode()&os.ModeSocket == 0 {
		return false
	}
	file, err := os.Open("/proc/net/unix")
	if err != nil {
		return false
	}
	defer file.Close()
	scanner := bufio.NewScanner(file)
	for scanner.Scan() {
		fields := strings.Fields(scanner.Text())
		if len(fields) >= 8 && fields[3] == "00010000" && fields[len(fields)-1] == socket {
			return true
		}
	}
	return false
}
