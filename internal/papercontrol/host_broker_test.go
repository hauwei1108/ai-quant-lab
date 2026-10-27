package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestInstallHostBrokerExtractsTheExactLocalImageAndServesItUntilTheSocketListens(t *testing.T) {
	f := newHostFixture(t)
	f.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
		if c.ExtraFiles == nil || len(c.ExtraFiles) != 0 {
			t.Fatal("host command would inherit the trading locks", c.Name, c.Args)
		}
		return f.run(ctx, c)
	})
	result, err := InstallHostBroker(context.Background(), f.cfg, f.image)
	if err != nil || result["status"] != "host_broker_installed" || result["reused"] != false || result["restarted"] != true {
		t.Fatalf("result=%v err=%v", result, err)
	}
	hex := strings.TrimPrefix(f.image, "sha256:")
	release := filepath.Join(f.brokerDir, "releases", hex)
	if info, err := os.Stat(filepath.Join(release, "gateway.py")); err != nil || info.Mode().Perm() != 0o755 {
		t.Fatalf("gateway %v %v", info, err)
	}
	if target, err := os.Readlink(filepath.Join(f.brokerDir, "current")); err != nil || target != release {
		t.Fatalf("current=%q %v", target, err)
	}
	for _, want := range []string{"docker create --pull never --name aiql-host-broker-extract-" + hex[:12] + " " + f.image + " true", "docker cp aiql-host-broker-extract-" + hex[:12] + ":/opt/aiql/host-broker/. ", "python3 -I -m venv ", "/venv/bin/pip install --disable-pip-version-check --no-index --find-links ", "chown -R root:root ", "systemctl daemon-reload", "systemctl enable aiql-host-broker.service", "systemctl restart aiql-host-broker.service"} {
		found := false
		for _, call := range f.calls {
			if strings.Contains(call, want) {
				found = true
			}
		}
		if !found {
			t.Fatalf("missing %q in %v", want, f.calls)
		}
	}
	for _, call := range f.calls {
		if strings.Contains(call, "docker pull") || strings.Contains(call, "amazonaws") {
			t.Fatal("the local host never pulls", call)
		}
	}
	if entries, _ := os.ReadDir(filepath.Join(f.brokerDir, "releases")); len(entries) != 1 {
		t.Fatalf("staging left behind: %v", entries)
	}
	// The same image again: the release is reused and a serving unit is left alone.
	f.calls = nil
	again, err := InstallHostBroker(context.Background(), f.cfg, f.image)
	if err != nil || again["reused"] != true || again["restarted"] != false || f.count("docker create") != 0 || f.count("systemctl restart") != 0 {
		t.Fatalf("again=%v err=%v calls=%v", again, err, f.calls)
	}
	// The unit stopped: the extracted release is reused and the unit restarted.
	f.brokerActive, f.listening, f.calls = false, false, nil
	third, err := InstallHostBroker(context.Background(), f.cfg, f.image)
	if err != nil || third["reused"] != true || third["restarted"] != true || f.count("docker create") != 0 || f.count("systemctl restart aiql-host-broker.service") != 1 {
		t.Fatalf("third=%v err=%v calls=%v", third, err, f.calls)
	}
}

func TestInstallHostBrokerRefusesForeignImagesAndCleansAFailedBuild(t *testing.T) {
	f := newHostFixture(t)
	f.images[f.other] = "dashboard"
	if _, err := InstallHostBroker(context.Background(), f.cfg, f.other); err == nil || PublicError(err, nil).Code != "paper_image_component_mismatch" || f.count("docker create") != 0 {
		t.Fatalf("foreign component accepted: %v %v", err, f.calls)
	}
	if _, err := InstallHostBroker(context.Background(), f.cfg, "sha256:not-hex"); err == nil || PublicError(err, nil).Code != "paper_image_invalid" {
		t.Fatalf("malformed image accepted: %v", err)
	}
	f.imageMissing = true
	if _, err := InstallHostBroker(context.Background(), f.cfg, f.image); err == nil || PublicError(err, nil).Code != "paper_image_missing" {
		t.Fatalf("missing image accepted: %v", err)
	}
	f.imageMissing, f.pipFails, f.calls = false, true, nil
	_, err := InstallHostBroker(context.Background(), f.cfg, f.image)
	if err == nil || PublicError(err, nil).Code != "host_broker_install_failed" {
		t.Fatalf("failed build accepted: %v", err)
	}
	if entries, _ := os.ReadDir(filepath.Join(f.brokerDir, "releases")); len(entries) != 0 {
		t.Fatalf("failed staging kept: %v", entries)
	}
	if _, err := os.Lstat(filepath.Join(f.brokerDir, "current")); !os.IsNotExist(err) {
		t.Fatal("failed build was published")
	}
	if f.count("docker rm -f aiql-host-broker-extract-") == 0 || f.count("systemctl") != 0 {
		t.Fatalf("cleanup or unit state wrong: %v", f.calls)
	}
}

func TestInstallHostBrokerFailsClosedWhenTheSocketNeverListens(t *testing.T) {
	f := newHostFixture(t)
	f.deaf = true
	if _, err := InstallHostBroker(context.Background(), f.cfg, f.image); err == nil || PublicError(err, nil).Code != "host_broker_socket_unavailable" {
		t.Fatalf("deaf Broker accepted: %v", err)
	}
}

func TestHostBrokerCommandServesOnlyThePaperImageUnderTheTickLock(t *testing.T) {
	f := newHostFixture(t)
	c, err := NewController(f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	f.pointer("paper", f.image)
	lock := filepath.Join(f.cfg.StateDir, "portfolio-runtime.lock")
	locked := false
	hostBrokerInstall = func(ctx context.Context, cfg Config, image string) (map[string]any, error) {
		locked = f.locks.held[lock] > 0
		f.installs = append(f.installs, image)
		return map[string]any{"status": "host_broker_installed"}, nil
	}
	if _, err := c.Execute(context.Background(), []string{"install-host-broker", f.other}); err == nil || PublicError(err, nil).Code != "host_broker_image_mismatch" || len(f.installs) != 0 {
		t.Fatalf("another image accepted next to a running Paper: %v %v", err, f.installs)
	}
	if _, err := c.Execute(context.Background(), []string{"install-host-broker", "latest"}); err == nil || PublicError(err, nil).Code != "paper_image_invalid" {
		t.Fatalf("tag accepted: %v", err)
	}
	value, err := c.Execute(context.Background(), []string{"install-host-broker", f.image})
	if err != nil || value.(map[string]any)["status"] != "host_broker_installed" || !locked || f.locks.held[lock] != 0 || len(f.installs) != 1 {
		t.Fatalf("value=%v err=%v locked=%v held=%d installs=%v", value, err, locked, f.locks.held[lock], f.installs)
	}
	// An empty host (no Paper pointer) accepts any local image.
	if err := os.Remove(filepath.Join(f.cfg.Root, "deployments", "paper.current")); err != nil {
		t.Fatal(err)
	}
	if _, err := c.Execute(context.Background(), []string{"install-host-broker", f.other}); err != nil || len(f.installs) != 2 || f.installs[1] != f.other {
		t.Fatalf("empty host refused: %v %v", err, f.installs)
	}
}

func TestADamagedPaperPointerFailsEveryCallerClosed(t *testing.T) {
	f := newHostFixture(t)
	f.copy("SHIOAJI_API_KEY", "PRIVATE_API_KEY_VALUE")
	f.copy("SHIOAJI_SECRET_KEY", "PRIVATE_SECRET_KEY_VALUE")
	f.brokerActive, f.listening = true, true
	pointer := filepath.Join(f.cfg.Root, "deployments", "paper.current")
	if err := os.Symlink(filepath.Join(f.root, "elsewhere"), pointer); err != nil {
		t.Fatal(err)
	}
	if _, err := deploymentPointer(f.cfg, "paper"); err == nil || PublicError(err, nil).Code != "paper_pointer_unreadable" {
		t.Fatalf("symlinked pointer read: %v", err)
	}
	c, err := NewController(f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	for _, args := range [][]string{{"install-host-broker", f.other}, {"validate-shioaji", f.other}, {"heal"}} {
		if _, err := c.Execute(context.Background(), args); err == nil || PublicError(err, nil).Code != "paper_pointer_unreadable" {
			t.Fatalf("%v treated a damaged pointer as an empty host: %v", args, err)
		}
	}
	if len(f.installs) != 0 || f.count("docker run") != 0 || f.count("systemctl restart") != 0 || f.count("systemctl stop") != 0 {
		t.Fatalf("a damaged pointer moved the Broker: installs=%v calls=%v", f.installs, f.calls)
	}
	d, err := NewDeployment(f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	if err := d.createContainer(context.Background(), "paper", f.other, false); err == nil || PublicError(err, nil).Code != "paper_pointer_unreadable" {
		t.Fatalf("container created over a damaged pointer: %v", err)
	}
	// A pointer that is not an exact image is invalid, not absent.
	if err := os.Remove(pointer); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(pointer, []byte("latest\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := deploymentPointer(f.cfg, "paper"); err == nil || PublicError(err, nil).Code != "paper_image_invalid" {
		t.Fatalf("tag pointer accepted: %v", err)
	}
	if err := os.Remove(pointer); err != nil {
		t.Fatal(err)
	}
	if image, err := deploymentPointer(f.cfg, "paper"); err != nil || image != "" {
		t.Fatalf("absent pointer: %q %v", image, err)
	}
}
