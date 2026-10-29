package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func applyHost(t *testing.T) (*hostFixture, *Deployment) {
	t.Helper()
	f := newHostFixture(t)
	f.copy("SHIOAJI_API_KEY", "PRIVATE_API_KEY_VALUE")
	f.copy("SHIOAJI_SECRET_KEY", "PRIVATE_SECRET_KEY_VALUE")
	f.pointer("paper", f.image)
	f.containers["aiql-operational"] = "running"
	f.brokerActive, f.listening = true, true
	database := filepath.Join(f.cfg.Root, "paper", "runtime", "runtime.sqlite3")
	if err := os.MkdirAll(filepath.Dir(database), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(database, []byte("sqlite"), 0o600); err != nil {
		t.Fatal(err)
	}
	d, err := NewDeployment(f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	return f, d
}

func TestReleaseProvesTheCandidateThenRecreatesThePaperContainerFromIt(t *testing.T) {
	f, d := applyHost(t)
	if err := d.release(context.Background(), f.other); err != nil {
		t.Fatal(err)
	}
	// The probe runs before the container is touched, on the candidate's Broker,
	// which then serves the new container without another restart.
	if !(f.index("docker run --name aiql-shioaji-broker-validation ") < f.index("docker stop -t 20 aiql-operational")) || f.count("docker run") != 3 {
		t.Fatalf("order: %v", f.calls)
	}
	if strings.Join(f.installs, ",") != f.other+","+f.other || f.stops != 0 {
		t.Fatalf("installs=%v stops=%d", f.installs, f.stops)
	}
	if create := f.find("docker create --pull never --name aiql-operational "); !strings.HasSuffix(create, " "+f.other) || !strings.Contains(create, " --env AIQL_INITIALIZE_DB=false ") {
		t.Fatalf("create: %s", create)
	}
	current, _ := os.ReadFile(filepath.Join(f.cfg.Root, "deployments", "paper.current"))
	previous, _ := os.ReadFile(filepath.Join(f.cfg.Root, "deployments", "paper.previous"))
	if string(current) != f.other+"\n" || string(previous) != f.image+"\n" {
		t.Fatalf("pointers current=%q previous=%q", current, previous)
	}
	for _, call := range f.calls {
		if strings.Contains(call, "/usr/local/bin/aiql-host") || strings.Contains(call, "docker pull") || strings.Contains(call, "image prune") || strings.Contains(call, "PRIVATE_") {
			t.Fatal("forbidden command", call)
		}
	}
}

func TestReleaseFailuresAreKnownUnlessTheDeadlineCutTheMutation(t *testing.T) {
	f, d := applyHost(t)
	f.probes["broker"] = CommandResult{ExitCode: 6, Stdout: recoveryCanonical(recoveryObject{"schema_version": "1", "status": "error", "error": recoveryObject{"code": "login_failed", "message": "PRIVATE"}})}
	err := d.release(context.Background(), f.other)
	if err == nil || deploymentUnsafeError(err) || PublicError(err, nil).Code != "shioaji_validation_failed" {
		t.Fatalf("validation failure must be a known, rollback-able failure: %v", err)
	}
	// The prior Broker is back and the running container was never touched.
	if strings.Join(f.installs, ",") != f.other+","+f.image || f.count("docker stop") != 0 || f.count("docker create --pull never --name aiql-operational") != 0 {
		t.Fatalf("installs=%v calls=%v", f.installs, f.calls)
	}
	if current, _ := os.ReadFile(filepath.Join(f.cfg.Root, "deployments", "paper.current")); string(current) != f.image+"\n" {
		t.Fatalf("pointer moved on a failed probe: %q", current)
	}
	cancelled, cancel := context.WithCancel(context.Background())
	cancel()
	err = d.release(cancelled, f.other)
	if err == nil || !deploymentUnsafeError(err) || deploymentCode(err) != "paper_release_terminal_unknown" {
		t.Fatalf("a cut mutation must hold, never roll back: %v", err)
	}
	if err := d.release(context.Background(), "latest"); err == nil || PublicError(err, nil).Code != "paper_image_invalid" {
		t.Fatalf("tag accepted: %v", err)
	}
}

func TestApplyConfigurationRecreatesTheSameImageWithTheSavedFinMindState(t *testing.T) {
	f, d := applyHost(t)
	f.copy("FINMIND_TOKEN", "PRIVATE_FINMIND_VALUE")
	if err := os.MkdirAll(f.cfg.StateDir, 0o700); err != nil {
		t.Fatal(err)
	}
	// The switch snapshot the configuration apply reads back, with the unit
	// files as the release path records them.
	units, err := d.unitFiles()
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(f.cfg.StateDir, "paper-switch.pending.json"), recoveryCanonical(recoveryObject{"finmind_mounted": true, "unit_files": units}), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := d.applyConfiguration(context.Background()); err != nil {
		t.Fatal(err)
	}
	create := f.find("docker create --pull never --name aiql-operational ")
	if !strings.HasSuffix(create, " "+f.image) || !strings.Contains(create, "FINMIND_TOKEN,target=/run/secrets/FINMIND_TOKEN,readonly") || f.count("docker run") != 0 || len(f.installs) != 0 {
		t.Fatalf("create=%s installs=%v calls=%v", create, f.installs, f.calls)
	}
	if current, _ := os.ReadFile(filepath.Join(f.cfg.Root, "deployments", "paper.current")); string(current) != f.image+"\n" {
		t.Fatalf("pointer changed by a configuration apply: %q", current)
	}
	// Without a serving Broker the configuration apply is refused as a known failure.
	f.brokerActive = false
	if err := d.applyConfiguration(context.Background()); err == nil || deploymentUnsafeError(err) || PublicError(err, nil).Code != "paper_configuration_apply_failed" {
		t.Fatalf("err=%v", err)
	}
}

func TestReleaseKnownFailureAfterTheProbesPutsThePriorBrokerBack(t *testing.T) {
	f, d := applyHost(t)
	// A read API storage path that is not a directory is a known failure that
	// happens after the probes and before the image pointer moves.
	readAPI := filepath.Join(f.cfg.Root, "paper", paperReadAPIDirectory)
	if err := os.MkdirAll(filepath.Dir(readAPI), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(readAPI, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	err := d.release(context.Background(), f.other)
	if err == nil || deploymentUnsafeError(err) || PublicError(err, nil).Code != "paper_read_api_storage_unavailable" {
		t.Fatalf("err=%v", err)
	}
	// The prior container keeps running, so the Broker serves its image again
	// and the definitions seeded from the candidate go back to the prior image's.
	if len(f.installs) < 2 || f.installs[len(f.installs)-1] != f.image || f.count("docker stop") != 0 {
		t.Fatalf("installs=%v calls=%v", f.installs, f.calls)
	}
	if seed := f.findLast("docker create --pull never --name aiql-seed-paper "); !strings.HasSuffix(seed, " "+f.image+" true") || f.count("docker create --pull never --name aiql-seed-paper ") != 2 {
		t.Fatalf("prior definitions not re-seeded: %v", f.calls)
	}
	if current, _ := os.ReadFile(filepath.Join(f.cfg.Root, "deployments", "paper.current")); string(current) != f.image+"\n" {
		t.Fatalf("pointer moved: %q", current)
	}
	// When the prior Broker cannot come back, the operation holds instead.
	baseInstall := hostBrokerInstall
	hostBrokerInstall = func(ctx context.Context, cfg Config, image string) (map[string]any, error) {
		if image == f.image {
			return nil, fail("host_broker_install_failed")
		}
		return baseInstall(ctx, cfg, image)
	}
	t.Cleanup(func() { hostBrokerInstall = baseInstall })
	err = d.release(context.Background(), f.other)
	if err == nil || !deploymentUnsafeError(err) || deploymentCode(err) != "paper_release_terminal_unknown" {
		t.Fatalf("err=%v", err)
	}
}

func TestReleaseFailureAfterThePointerMovedHoldsAsTerminalUnknown(t *testing.T) {
	f, d := applyHost(t)
	f.createFail = true
	err := d.release(context.Background(), f.other)
	if err == nil || !deploymentUnsafeError(err) || deploymentCode(err) != "paper_release_terminal_unknown" {
		t.Fatalf("a replaced container with no successor must hold: %v", err)
	}
	if current, _ := os.ReadFile(filepath.Join(f.cfg.Root, "deployments", "paper.current")); string(current) != f.other+"\n" {
		t.Fatalf("pointer %q", current)
	}
	// The same hold protects a configuration apply, whose container is replaced too.
	f.createFail = false
	if err := os.MkdirAll(f.cfg.StateDir, 0o700); err != nil {
		t.Fatal(err)
	}
	units, err := d.unitFiles()
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(f.cfg.StateDir, "paper-switch.pending.json"), recoveryCanonical(recoveryObject{"finmind_mounted": false, "unit_files": units}), 0o600); err != nil {
		t.Fatal(err)
	}
	f.pointer("paper", f.image)
	f.createFail = true
	if err := d.applyConfiguration(context.Background()); err == nil || !deploymentUnsafeError(err) {
		t.Fatalf("configuration apply with a lost container reported as known: %v", err)
	}
}

func TestReleaseCancelledAfterTheProbesPutsThePriorBrokerBackAndHolds(t *testing.T) {
	f, d := applyHost(t)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	// The request ends after the successful probe, before the pointer moves.
	f.commandHook = func(text string) {
		if strings.HasPrefix(text, "docker create --pull never --name aiql-seed-paper ") {
			cancel()
		}
	}
	err := d.release(ctx, f.other)
	if err == nil || !deploymentUnsafeError(err) || deploymentCode(err) != "paper_release_terminal_unknown" {
		t.Fatalf("a cut release must hold: %v", err)
	}
	// The prior container was never touched and its Broker is back; the hold stands.
	if f.installs[len(f.installs)-1] != f.image || f.count("docker stop") != 0 || f.count("docker create --pull never --name aiql-operational") != 0 {
		t.Fatalf("installs=%v calls=%v", f.installs, f.calls)
	}
	if current, _ := os.ReadFile(filepath.Join(f.cfg.Root, "deployments", "paper.current")); string(current) != f.image+"\n" {
		t.Fatalf("pointer moved: %q", current)
	}
}

func TestReleaseHoldsWhenTheProbeCannotRestoreOrStopTheBroker(t *testing.T) {
	f, d := applyHost(t)
	f.probes["broker"] = CommandResult{ExitCode: 6, Stdout: recoveryCanonical(recoveryObject{"schema_version": "1", "status": "error", "error": recoveryObject{"code": "login_failed", "message": "PRIVATE"}})}
	baseInstall := hostBrokerInstall
	hostBrokerInstall = func(ctx context.Context, cfg Config, image string) (map[string]any, error) {
		if image == f.image {
			return nil, fail("host_broker_install_failed")
		}
		return baseInstall(ctx, cfg, image)
	}
	t.Cleanup(func() { hostBrokerInstall = baseInstall })
	f.stopFails = true
	// The gateway may still serve the candidate next to the running prior
	// container: never a known failure that a restore would build on.
	err := d.release(context.Background(), f.other)
	if err == nil || !deploymentUnsafeError(err) || deploymentCode(err) != "paper_release_terminal_unknown" {
		t.Fatalf("err=%v", err)
	}
	if f.count("docker stop -t 20 aiql-operational") != 0 || f.count("docker create --pull never --name aiql-operational") != 0 {
		t.Fatalf("prior container touched: %v", f.calls)
	}
	if current, _ := os.ReadFile(filepath.Join(f.cfg.Root, "deployments", "paper.current")); string(current) != f.image+"\n" {
		t.Fatalf("pointer moved: %q", current)
	}
}
