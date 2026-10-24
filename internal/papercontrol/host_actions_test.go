package papercontrol

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// dashboardEndpoint is the test's hand on the Dashboard health endpoint: the
// Dashboard answers healthy unless it runs the bad image or the endpoint is down.
type dashboardEndpoint struct {
	bad  string
	down bool
}

// hostActionsHost is a Paper host with the Dashboard runner path and health
// endpoint under the test's control.
func hostActionsHost(t *testing.T) (*hostFixture, *Controller, *Deployment, *dashboardEndpoint) {
	t.Helper()
	f, c := capabilityHost(t)
	endpoint := &dashboardEndpoint{}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if endpoint.down || endpoint.bad != "" && f.containerImages[dashboardContainer] == endpoint.bad {
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
		_, _ = w.Write([]byte(`{"status":"ok","mode":"paper","read_only":true,"configuration":"available"}`))
	}))
	t.Cleanup(server.Close)
	f.cfg.Configuration["dashboard_healthz"] = server.URL
	f.cfg.Configuration["dashboard_runner"] = filepath.Join(f.root, "usr/local/bin/aiql-dashboard-paper-run")
	f.cfg.Configuration["CONTROL_BUNDLE_SHA256"] = strings.Repeat("b", 64)
	// The installed host has its state directory and an initialized Development
	// database behind the Development pointer.
	if err := os.MkdirAll(f.cfg.StateDir, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(f.cfg.Root, "development", "runtime"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(f.cfg.Root, "development", "runtime", "runtime.sqlite3"), []byte("fixture"), 0o644); err != nil {
		t.Fatal(err)
	}
	d, err := NewDeployment(f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	return f, c, d, endpoint
}

// assertPaperUntouched fails when any command changed the Paper or Live
// container: the host actions only read them.
func assertPaperUntouched(t *testing.T, f *hostFixture) {
	t.Helper()
	for _, call := range f.calls {
		for _, verb := range []string{"docker stop ", "docker rm ", "docker start ", "docker create ", "docker restart "} {
			if strings.HasPrefix(call, verb) && (strings.Contains(call, " aiql-operational") || strings.Contains(call, " aiql-live")) {
				t.Fatalf("Paper or Live touched: %s", call)
			}
		}
	}
}

// The safety path's own restart of Paper supersedes the Owner's stop; a
// restart that failed leaves the record, and Paper, as they were.
func TestSafetyBrokerRepairClearsTheOwnerStopOnlyAfterItRestartsPaper(t *testing.T) {
	for _, restarts := range []bool{false, true} {
		t.Run(map[bool]string{false: "restart_failed", true: "restarted"}[restarts], func(t *testing.T) {
			f, _, _, _ := hostActionsHost(t)
			ctx := context.Background()
			f.exec = func(cmd Command) (CommandResult, bool) {
				if strings.Join(cmd.Args, " ") == "exec "+f.cfg.Paper+" test -S /run/aiql-broker/broker.sock" {
					return CommandResult{ExitCode: 1}, true
				}
				return CommandResult{}, false
			}
			base := f.cfg.Runner
			f.cfg.Runner = recoveryTestRunner(func(ctx context.Context, cmd Command) (CommandResult, error) {
				if !restarts && cmd.Name == "docker" && strings.Join(cmd.Args, " ") == "restart "+f.cfg.Paper {
					return CommandResult{ExitCode: 1}, nil
				}
				return base.Run(ctx, cmd)
			})
			c, err := NewController(f.cfg)
			if err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(c.recovery.gate, []byte("{}"), 0o600); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(ownerStoppedPath(f.cfg), []byte(containerID(f.cfg.Paper)+" 2026-10-23T01:00:00.5Z\n"), 0o600); err != nil {
				t.Fatal(err)
			}
			// Health never returns, so the repair ends in an error either way.
			if err := c.ensureSafetyBroker(ctx); err == nil {
				t.Fatal("repair without a Broker socket in Paper succeeded")
			}
			if recoveryExists(ownerStoppedPath(f.cfg)) == restarts {
				t.Fatalf("record after restarted=%v: present=%v", restarts, recoveryExists(ownerStoppedPath(f.cfg)))
			}
		})
	}
}

func TestContainerStartStopAndLogsKeepTheRetiredGuards(t *testing.T) {
	f, c, _, _ := hostActionsHost(t)
	ctx := context.Background()
	if _, err := c.ContainerStart(ctx, "live"); err == nil || PublicError(err, nil).Code != "live_start_forbidden" {
		t.Fatalf("live start: %v", err)
	}
	if _, err := c.ContainerStart(ctx, "staging"); err == nil || PublicError(err, nil).Code != "paper_environment_invalid" {
		t.Fatalf("unknown environment: %v", err)
	}
	// A Recovery Gate refuses to start or stop Paper; stopping the Live
	// skeleton only reduces risk and is never refused.
	if err := os.WriteFile(c.recovery.gate, []byte("{}"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := c.ContainerStart(ctx, "paper"); err == nil || PublicError(err, nil).Code != "recovery_gate_present" {
		t.Fatalf("gated start: %v", err)
	}
	if _, err := c.ContainerStop(ctx, "paper"); err == nil || PublicError(err, nil).Code != "recovery_gate_present" {
		t.Fatalf("gated stop: %v", err)
	}
	if value, err := c.ContainerStop(ctx, "live"); err != nil || value["status"] != "stopped" || f.count("docker stop -t 20 aiql-live") != 1 {
		t.Fatalf("live stop: %s %v", recoveryCanonical(value), err)
	}
	if err := os.Remove(c.recovery.gate); err != nil {
		t.Fatal(err)
	}
	// An absent Paper container is not rebuilt here: the release path owns that.
	delete(f.containers, "aiql-operational")
	if _, err := c.ContainerStart(ctx, "paper"); err == nil || PublicError(err, nil).Code != "paper_container_absent" || f.count("docker create") != 0 {
		t.Fatalf("absent paper: %v calls=%v", err, f.calls)
	}
	f.containers["aiql-operational"] = "running"
	if value, err := c.ContainerStart(ctx, "paper"); err != nil || value["status"] != "started" || value["recreated"] != false {
		t.Fatalf("paper start: %s %v", recoveryCanonical(value), err)
	}
	// An absent Development container is rebuilt from its own pointer, under
	// the Development lock, and started.
	f.pointer("development", f.image)
	lock := filepath.Join(f.cfg.StateDir, "development-control.lock")
	locked := false
	f.commandHook = func(text string) {
		if strings.HasPrefix(text, "docker create --pull never --name aiql-development ") && f.locks.Owned(lock) && !f.locks.Owned(filepath.Join(f.cfg.StateDir, "control.lock")) {
			locked = true
		}
	}
	value, err := c.ContainerStart(ctx, "development")
	if err != nil || value["recreated"] != true || !locked || !strings.Contains(f.find("docker create --pull never --name aiql-development "), " --restart no --memory 1200m ") || f.containers[developmentContainer] != "running" {
		t.Fatalf("development start: %s %v locked=%v", recoveryCanonical(value), err, locked)
	}
	f.commandHook = nil
	// Stopping Paper needs a verified pause: active trading timers or a
	// trading service still running refuse it before anything is stopped, and
	// a Recovery Gate that appears while the pause is verified is caught again
	// under the tick lock.
	tick := filepath.Join(f.cfg.StateDir, "portfolio-runtime.lock")
	f.timersActive = true
	if _, err := c.ContainerStop(ctx, "paper"); err == nil || PublicError(err, nil).Code != "portfolio_timers_not_paused" {
		t.Fatalf("active timers: %v", err)
	}
	f.timersActive, f.servicesActive = false, true
	if _, err := c.ContainerStop(ctx, "paper"); err == nil || PublicError(err, nil).Code != "portfolio_service_not_idle" {
		t.Fatalf("active service: %v", err)
	}
	f.servicesActive = false
	f.commandHook = func(text string) {
		if strings.HasPrefix(text, "systemctl show ") {
			if err := os.WriteFile(c.recovery.gate, []byte("{}"), 0o600); err != nil {
				t.Fatal(err)
			}
		}
	}
	if _, err := c.ContainerStop(ctx, "paper"); err == nil || PublicError(err, nil).Code != "recovery_gate_present" || f.count("docker stop -t 20 aiql-operational") != 0 {
		t.Fatalf("gate under the tick lock: %v calls=%v", err, f.calls)
	}
	if err := os.Remove(c.recovery.gate); err != nil {
		t.Fatal(err)
	}
	// From a verified pause the stop takes the trading tick lock without
	// waiting, so no order step is cut; a tick in flight refuses the stop.
	f.commandHook = func(text string) {
		if text == "docker stop -t 20 aiql-operational" && !f.locks.Owned(tick) {
			t.Fatal("Paper stopped without the tick lock")
		}
	}
	if value, err := c.ContainerStop(ctx, "paper"); err != nil || value["status"] != "stopped" {
		t.Fatalf("paper stop: %s %v", recoveryCanonical(value), err)
	}
	f.commandHook = nil
	// The Owner's stop is recorded so heal and the watchdog leave Paper
	// stopped; the Owner's start clears the record.
	if record, err := os.ReadFile(ownerStoppedPath(f.cfg)); err != nil || string(record) != containerID("aiql-operational")+" 2026-10-23T01:00:00.5Z\n" {
		t.Fatalf("the Owner's stop was not recorded with its container: %q %v", record, err)
	}
	if state := c.hostStatus(ctx)["paper_stopped_by_owner"]; state != "honoured" {
		t.Fatalf("status of the Owner's stop: %v", state)
	}
	// Under a Recovery Gate the watchdog alerts instead, and status says so.
	if err := os.WriteFile(c.recovery.gate, []byte("{}"), 0o600); err != nil {
		t.Fatal(err)
	}
	if state := c.hostStatus(ctx)["paper_stopped_by_owner"]; state != "gated" {
		t.Fatalf("status of the Owner's stop under a Gate: %v", state)
	}
	if err := os.Remove(c.recovery.gate); err != nil {
		t.Fatal(err)
	}
	f.containers["aiql-operational"] = "exited"
	f.health = []string{"exited none"}
	if heal, err := c.Heal(ctx); err != nil || heal["reason"] != "owner_stopped" || f.count("docker restart") != 0 {
		t.Fatalf("heal after the Owner's stop: %v %v", heal, err)
	}
	record := func(line string) {
		t.Helper()
		if err := os.WriteFile(ownerStoppedPath(f.cfg), []byte(line), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	stopped := containerID("aiql-operational") + " 2026-10-23T01:00:00.5Z\n"
	// A record that no longer describes Paper is stale: heal watches that
	// Paper as usual and, once it has restarted it, removes the record.
	restarts := 0
	for _, stale := range []struct {
		name, state, finished, id, record string
	}{
		// Runs again (safe-close or a manual docker start restarted it).
		{name: "running", state: "running", record: stopped},
		// Stopped again later by something else (a failed release, a failed
		// boot restart).
		{name: "later stop", state: "exited", finished: "2026-10-23T03:00:00Z", record: stopped},
		// Recreated by a release: a new container with the same name.
		{name: "recreated", state: "exited", id: strings.Repeat("c", 64), record: stopped},
		// A record changed by hand compares as written, as in the watchdog.
		{name: "edited", state: "exited", record: containerID("aiql-operational") + " 2026-10-23T01:00:00.5Z \n"},
	} {
		record(stale.record)
		f.containers["aiql-operational"] = stale.state
		f.finishedAt = map[string]string{"aiql-operational": stale.finished}
		f.ids = map[string]string{"aiql-operational": stale.id}
		f.health = []string{stale.state + " none", "running healthy"}
		if state := c.hostStatus(ctx)["paper_stopped_by_owner"]; state != "stale" {
			t.Fatalf("%s: status %v", stale.name, state)
		}
		restarts++
		if heal, err := c.Heal(ctx); err != nil || heal["status"] != "healed" || f.count("docker restart aiql-operational") != restarts || recoveryExists(ownerStoppedPath(f.cfg)) {
			t.Fatalf("%s: heal beside a stale record: %v %v", stale.name, heal, err)
		}
	}
	f.finishedAt, f.ids = nil, nil
	// A Paper that never started when the Owner stopped it keeps docker's zero
	// finish time and is honoured the same way.
	record(containerID("aiql-operational") + " 0001-01-01T00:00:00Z\n")
	f.containers["aiql-operational"] = "created"
	f.health = []string{"created none"}
	if heal, err := c.Heal(ctx); err != nil || heal["reason"] != "owner_stopped" || f.count("docker restart aiql-operational") != restarts {
		t.Fatalf("heal after the Owner stopped a created Paper: %v %v", heal, err)
	}
	record(stopped)
	f.containers["aiql-operational"] = "exited"
	// A record docker cannot confirm keeps heal away; the watchdog still alerts.
	base := c.cfg.Runner
	c.cfg.Runner = recoveryTestRunner(func(ctx context.Context, cmd Command) (CommandResult, error) {
		if strings.Join(cmd.Args, " ") == "inspect --format {{.Id}} {{.State.Status}} {{.State.FinishedAt}} aiql-operational" {
			return CommandResult{ExitCode: 1, Stderr: []byte("Cannot connect to the Docker daemon")}, nil
		}
		return base.Run(ctx, cmd)
	})
	if heal, err := c.Heal(ctx); err != nil || heal["reason"] != "paper_state_unknown" || f.count("docker restart aiql-operational") != restarts || !recoveryExists(ownerStoppedPath(f.cfg)) {
		t.Fatalf("heal with an unconfirmed record: %v %v", heal, err)
	}
	c.cfg.Runner = base
	if value, err := c.ContainerStart(ctx, "paper"); err != nil || value["status"] != "started" || recoveryExists(ownerStoppedPath(f.cfg)) {
		t.Fatalf("start after the Owner's stop: %s %v", recoveryCanonical(value), err)
	}
	f.cfg.Locks = &busyLocks{recoveryTestLocks: f.locks, busy: map[string]bool{"portfolio-runtime.lock": true}}
	busy, err := NewController(f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := busy.ContainerStop(ctx, "paper"); err == nil || PublicError(err, nil).Code != "tick_in_progress" {
		t.Fatalf("busy tick: %v", err)
	}
	// Logs: a bounded line count, the container's output as lines.
	for _, lines := range []string{"0", "10000", "-1", "x"} {
		if _, err := c.ContainerLogs(ctx, "paper", lines); err == nil || PublicError(err, nil).Code != "control_arguments_invalid" {
			t.Fatalf("lines %q: %v", lines, err)
		}
	}
	f.logs = "first line\nsecond line\n"
	value, err = c.ContainerLogs(ctx, "paper", "50")
	if err != nil || f.count("docker logs --tail 50 aiql-operational") != 1 {
		t.Fatalf("logs: %v", err)
	}
	if lines, _ := value["stdout"].([]string); len(lines) != 2 || lines[1] != "second line" {
		t.Fatalf("log lines: %s", recoveryCanonical(value))
	}
}

func TestReleaseDevelopmentProvesHealthStopsAndRollsBackToThePreviousImage(t *testing.T) {
	f, _, d, _ := hostActionsHost(t)
	ctx := context.Background()
	f.pointer("development", f.image)
	f.containers[developmentContainer] = "exited"
	lock := filepath.Join(f.cfg.StateDir, "development-control.lock")
	locked := false
	f.commandHook = func(text string) {
		if strings.HasPrefix(text, "docker create --pull never --name aiql-development ") && f.locks.Owned(lock) {
			locked = true
		}
	}
	value, err := d.ReleaseDevelopment(ctx, f.other)
	if err != nil || value["status"] != "deployed" || value["target"] != "development" || value["protected_paper_state_unchanged"] != true || !locked {
		t.Fatalf("value=%s err=%v locked=%v", recoveryCanonical(value), err, locked)
	}
	create := f.find("docker create --pull never --name aiql-development ")
	if !strings.Contains(create, " --restart no --memory 1200m ") || !strings.HasSuffix(create, " "+f.other) || f.index(create) > f.index("docker start aiql-development") || f.index("docker start aiql-development") > f.index("docker stop -t 20 aiql-development") {
		t.Fatalf("development release order: %v", f.calls)
	}
	if pointer, _ := deploymentPointer(f.cfg, "development"); pointer != f.other || f.containers[developmentContainer] != "exited" {
		t.Fatalf("pointer=%s state=%s", pointer, f.containers[developmentContainer])
	}
	assertPaperUntouched(t, f)
	f.commandHook = nil
	// A release whose container never gets healthy goes back to the previous
	// image, stopped as it was, and reports the verified restore.
	third := "sha256:" + strings.Repeat("e", 64)
	f.images[third] = "runtime"
	f.healthHook = func(name string) string {
		if name == developmentContainer && f.containerImages[name] == third {
			return "running starting"
		}
		return "running healthy"
	}
	_, err = d.ReleaseDevelopment(ctx, third)
	failure := PublicError(err, nil)
	if err == nil || failure.Code != "paper_container_unhealthy" || failure.Details["original_restored"] != true {
		t.Fatalf("failed release: %v %v", err, failure.Details)
	}
	if pointer, _ := deploymentPointer(f.cfg, "development"); pointer != f.other || f.containerImages[developmentContainer] != f.other || f.containers[developmentContainer] != "exited" {
		t.Fatalf("restore: pointer=%s image=%s state=%s", pointer, f.containerImages[developmentContainer], f.containers[developmentContainer])
	}
	assertPaperUntouched(t, f)
	f.healthHook = nil
	// Without a previous image the failed release leaves no Development
	// container and no pointer.
	if err := os.Remove(filepath.Join(f.cfg.Root, "deployments", "development.current")); err != nil {
		t.Fatal(err)
	}
	delete(f.containers, developmentContainer)
	f.healthHook = func(name string) string {
		if name == developmentContainer {
			return "running starting"
		}
		return "running healthy"
	}
	_, err = d.ReleaseDevelopment(ctx, third)
	failure = PublicError(err, nil)
	if err == nil || failure.Details["original_restored"] != true || f.containers[developmentContainer] != "" || recoveryExists(filepath.Join(f.cfg.Root, "deployments", "development.current")) {
		t.Fatalf("first release failure: %v %v state=%q", err, failure.Details, f.containers[developmentContainer])
	}
	// A container that existed without a pointer is gone after the failed
	// first release, which is not the original state: the restore is reported
	// as not verified.
	f.containers[developmentContainer], f.containerImages[developmentContainer] = "exited", f.other
	_, err = d.ReleaseDevelopment(ctx, third)
	failure = PublicError(err, nil)
	if err == nil || failure.Details["original_restored"] != false || f.containers[developmentContainer] != "" {
		t.Fatalf("unpointed container: %v %v state=%q", err, failure.Details, f.containers[developmentContainer])
	}
	// A restored container whose health never comes back is stopped and the
	// restore reported as not verified.
	f.pointer("development", f.other)
	f.containers[developmentContainer], f.containerImages[developmentContainer] = "exited", f.other
	f.healthHook = func(name string) string {
		if name == developmentContainer {
			return "running starting"
		}
		return "running healthy"
	}
	_, err = d.ReleaseDevelopment(ctx, third)
	failure = PublicError(err, nil)
	if err == nil || failure.Details["original_restored"] != false || f.containers[developmentContainer] != "exited" || f.containerImages[developmentContainer] != f.other {
		t.Fatalf("unhealthy restore: %v %v state=%q image=%q", err, failure.Details, f.containers[developmentContainer], f.containerImages[developmentContainer])
	}
	f.healthHook = nil
	assertPaperUntouched(t, f)
	f.assertNoPrivateOutput()
}

func TestReleaseDashboardInstallsTheImageFilesAndRestoresThemOnFailure(t *testing.T) {
	f, _, d, endpoint := hostActionsHost(t)
	ctx := context.Background()
	paths := dashboardPaths(f.cfg)
	first, second := "sha256:"+strings.Repeat("d", 64), "sha256:"+strings.Repeat("e", 64)
	f.images[first], f.images[second] = "dashboard", "dashboard"
	// Not a Dashboard image: refused before anything is read or changed.
	if _, err := d.ReleaseDashboard(ctx, f.other); err == nil || PublicError(err, nil).Code != "paper_image_component_mismatch" || len(f.find("docker create")) != 0 {
		t.Fatalf("runtime image: %v", err)
	}
	// A first install: no files, no unit, no service.
	lock := filepath.Join(f.cfg.StateDir, "dashboard-control.lock")
	locked := false
	f.commandHook = func(text string) {
		if text == "systemctl restart "+dashboardUnit && f.locks.Owned(lock) {
			locked = true
		}
	}
	value, err := d.ReleaseDashboard(ctx, first)
	if err != nil || value["status"] != "deployed" || value["target"] != "dashboard" || value["protected_paper_state_unchanged"] != true || !locked {
		t.Fatalf("value=%s err=%v locked=%v", recoveryCanonical(value), err, locked)
	}
	runner, err := os.ReadFile(paths.runner)
	if err != nil || string(runner) != "#!/bin/bash\nnew-runner\n" {
		t.Fatalf("runner %q %v", runner, err)
	}
	if info, err := os.Lstat(paths.runner); err != nil || info.Mode().Perm() != 0o755 {
		t.Fatalf("runner mode %v %v", info, err)
	}
	if unit, err := os.ReadFile(paths.unit); err != nil || !strings.Contains(string(unit), "new-unit") {
		t.Fatalf("unit %q %v", unit, err)
	}
	if pointer, err := os.ReadFile(paths.pointer); err != nil || strings.TrimSpace(string(pointer)) != first || !f.dashboardEnabled || !f.dashboardActive || f.containerImages[dashboardContainer] != first {
		t.Fatalf("pointer %q %v enabled=%v active=%v image=%s", pointer, err, f.dashboardEnabled, f.dashboardActive, f.containerImages[dashboardContainer])
	}
	if f.count("systemctl stop "+dashboardUnit) != 0 || f.index("systemctl daemon-reload") > f.index("systemctl enable "+dashboardUnit) || f.index("systemctl enable "+dashboardUnit) > f.index("systemctl restart "+dashboardUnit) {
		t.Fatalf("first install order: %v", f.calls)
	}
	carrier := f.find("docker create --pull never --name aiql-dashboard-release-")
	if !strings.Contains(carrier, " --network none --entrypoint /bin/true "+first) || f.count("docker rm -f aiql-dashboard-release-") != 1 {
		t.Fatalf("carrier: %v", f.calls)
	}
	assertPaperUntouched(t, f)
	f.commandHook = nil
	// A release whose Dashboard never answers healthy on the new image puts the
	// previous runner, unit and pointer back, keeps the service enabled and
	// restarts it on the previous image, which answers healthy again.
	endpoint.bad = second
	f.calls = nil
	_, err = d.ReleaseDashboard(ctx, second)
	failure := PublicError(err, nil)
	if err == nil || failure.Code != "dashboard_unhealthy" || failure.Details["original_restored"] != true {
		t.Fatalf("failed release: %v %v", err, failure.Details)
	}
	if pointer, err := os.ReadFile(paths.pointer); err != nil || strings.TrimSpace(string(pointer)) != first || !f.dashboardEnabled || !f.dashboardActive || f.containerImages[dashboardContainer] != first {
		t.Fatalf("restore: pointer %q %v enabled=%v active=%v image=%s", pointer, err, f.dashboardEnabled, f.dashboardActive, f.containerImages[dashboardContainer])
	}
	if runner, err := os.ReadFile(paths.runner); err != nil || string(runner) != "#!/bin/bash\nnew-runner\n" {
		t.Fatalf("restored runner %q %v", runner, err)
	}
	if f.index("systemctl stop "+dashboardUnit) > f.index("systemctl daemon-reload") || f.count("systemctl restart "+dashboardUnit) != 2 {
		t.Fatalf("restore order: %v", f.calls)
	}
	assertPaperUntouched(t, f)
	// The restore itself is verified: with the endpoint down, the previous
	// image does not answer either and the restore is reported as not verified.
	endpoint.down = true
	_, err = d.ReleaseDashboard(ctx, second)
	if failure = PublicError(err, nil); err == nil || failure.Code != "dashboard_unhealthy" || failure.Details["original_restored"] != false {
		t.Fatalf("second failed release: %v %v", err, failure.Details)
	}
	endpoint.down = false
	if pointer, err := os.ReadFile(paths.pointer); err != nil || strings.TrimSpace(string(pointer)) != first {
		t.Fatalf("pointer after the unverified restore %q %v", pointer, err)
	}
	// A service that cannot be stopped is not released over; nothing changed.
	f.dashboardStopFails = true
	_, err = d.ReleaseDashboard(ctx, second)
	if failure = PublicError(err, nil); err == nil || failure.Code != "dashboard_service_stop_failed" {
		t.Fatalf("stop failure: %v", err)
	}
	if runner, err := os.ReadFile(paths.runner); err != nil || string(runner) != "#!/bin/bash\nnew-runner\n" {
		t.Fatalf("runner after the stop failure %q %v", runner, err)
	}
	f.dashboardStopFails = false
	// A first install that fails removes everything it added and leaves no
	// enabled or running service.
	g, _, e, other := hostActionsHost(t)
	other.bad = first
	g.images[first] = "dashboard"
	gPaths := dashboardPaths(g.cfg)
	_, err = e.ReleaseDashboard(ctx, first)
	failure = PublicError(err, nil)
	if err == nil || failure.Code != "dashboard_unhealthy" || failure.Details["original_restored"] != true {
		t.Fatalf("first install failure: %v %v", err, failure.Details)
	}
	for _, path := range []string{gPaths.runner, gPaths.unit, gPaths.pointer} {
		if recoveryExists(path) {
			t.Fatalf("%s left behind by the failed first install", path)
		}
	}
	if g.dashboardEnabled || g.dashboardActive || g.containers[dashboardContainer] != "" || g.count("systemctl disable "+dashboardUnit) != 1 {
		t.Fatalf("first install service state: enabled=%v active=%v", g.dashboardEnabled, g.dashboardActive)
	}
	assertPaperUntouched(t, g)
	// An image without the host-control files changes nothing.
	g.dashboardImageBare = true
	g.calls = nil
	if _, err := e.ReleaseDashboard(ctx, first); err == nil || PublicError(err, nil).Code != "dashboard_release_extract_failed" {
		t.Fatalf("bare image: %v calls=%v", err, g.calls)
	}
	for _, verb := range []string{"systemctl stop ", "systemctl disable ", "systemctl enable ", "systemctl restart ", "systemctl daemon-reload"} {
		if g.count(verb) != 0 {
			t.Fatalf("bare image changed the service: %v", g.calls)
		}
	}
	f.assertNoPrivateOutput()
	g.assertNoPrivateOutput()
}

func TestVerifyRuntimeRunsTheCandidateIsolatedAndRemovesIt(t *testing.T) {
	f, _, d, _ := hostActionsHost(t)
	ctx := context.Background()
	attempts := 0
	f.exec = func(c Command) (CommandResult, bool) {
		if strings.Contains(execText(c), " quant-cloud-runtime check --environment development --db /var/lib/aiql/runtime.sqlite3") {
			attempts++
			if attempts < 3 {
				return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_RUNTIME_TRACE")}, true
			}
			return CommandResult{}, true
		}
		return CommandResult{}, false
	}
	value, err := d.VerifyRuntime(ctx, f.other)
	if err != nil || value["status"] != "candidate_verified" || value["protected_paper_state_unchanged"] != true || value["broker_access"] != false || attempts != 3 {
		t.Fatalf("value=%s err=%v attempts=%d", recoveryCanonical(value), err, attempts)
	}
	create := f.find("docker create --pull never --name aiql-runtime-candidate-")
	for _, want := range []string{" --network none --read-only --user 10001:10001 --memory 512m --cpus 1 --pids-limit 128 --cap-drop ALL --security-opt no-new-privileges:true --tmpfs /tmp:rw,nosuid,nodev,size=256m --tmpfs /run/aiql:rw,nosuid,nodev,uid=10001,gid=10001 --env AIQL_ENVIRONMENT=development --env AIQL_INITIALIZE_DB=true --env AIQL_TRANSACTION_AUTHORITY=false --env AIQL_LIVE_EFFECT=none --mount type=bind,source=" + filepath.Join(f.cfg.StateDir, "candidate."), ",target=/var/lib/aiql " + f.other} {
		if !strings.Contains(create, want) {
			t.Fatalf("create lacks %q:\n%s", want, create)
		}
	}
	for _, forbidden := range []string{"/run/aiql-broker", "aiql-secrets", f.paper()} {
		if strings.Contains(create, forbidden) {
			t.Fatalf("candidate reaches %q", forbidden)
		}
	}
	directory := strings.TrimSuffix(strings.TrimPrefix(create[strings.Index(create, "type=bind,source=")+len("type=bind,source="):], ""), ",target=/var/lib/aiql "+f.other)
	owned := false
	for _, record := range f.chowns {
		if record.path == directory && record.uid == runtimeImageUID && record.gid == runtimeImageUID {
			owned = true
		}
	}
	if !owned || recoveryExists(directory) || f.count("docker rm -f aiql-runtime-candidate-") != 1 {
		t.Fatalf("candidate directory owned=%v exists=%v calls=%v", owned, recoveryExists(directory), f.calls)
	}
	assertPaperUntouched(t, f)
	// A candidate that never passes its check fails closed and is removed too.
	f.exec = func(c Command) (CommandResult, bool) {
		if strings.Contains(execText(c), " quant-cloud-runtime check ") {
			return CommandResult{ExitCode: 1}, true
		}
		return CommandResult{}, false
	}
	if _, err := d.VerifyRuntime(ctx, f.other); err == nil || PublicError(err, nil).Code != "paper_candidate_unhealthy" || f.count("docker rm -f aiql-runtime-candidate-") != 2 {
		t.Fatalf("unhealthy candidate: %v", err)
	}
	if matches, _ := filepath.Glob(filepath.Join(f.cfg.StateDir, "candidate.*")); len(matches) != 0 {
		t.Fatalf("candidate directories left: %v", matches)
	}
	// Protected state that moves while the candidate runs discards the proof.
	f.exec = nil
	f.commandHook = func(text string) {
		if strings.HasPrefix(text, "docker start aiql-runtime-candidate-") {
			f.timersActive = true
		}
	}
	if _, err := d.VerifyRuntime(ctx, f.other); err == nil || PublicError(err, nil).Code != "paper_candidate_protected_state_changed" {
		t.Fatalf("moved state: %v", err)
	}
	f.assertNoPrivateOutput()
}

func hostToolRequest(tool string, arguments ...string) string {
	raw, _ := json.Marshal(map[string]any{"schema_version": 1, "tool": tool, "arguments": arguments})
	return base64.RawURLEncoding.EncodeToString(raw)
}

func TestRunHostToolRoutesHistoricalReadsToTheBoundedWorkerAndTheRestToThePaperImage(t *testing.T) {
	f, c, _, _ := hostActionsHost(t)
	ctx := context.Background()
	request := hostToolRequest("market", "data", "sync", "--source", "shioaji", "--dataset", "futures-kbars", "--product", "TX", "--start", "2026-10-01", "--end", "2026-10-20")
	// The worker refuses the request: nothing runs.
	if _, err := c.RunHostTool(ctx, request); err == nil || PublicError(err, nil).Code != "host_tool_request_invalid" || f.count("systemd-run") != 0 {
		t.Fatalf("refused route: %v", err)
	}
	if _, err := c.RunHostTool(ctx, strings.Repeat("a", hostToolRequestBound+1)); err == nil || PublicError(err, nil).Code != "host_tool_request_invalid" || f.count("python3") != 1 {
		t.Fatalf("oversized request: %v", err)
	}
	// The historical read: a transient service under the Broker account with
	// the Development data root writable, no Broker install, no container.
	f.route = "historical"
	envelope := `{"tool":"market","command":"data sync","status":"ok","data":{"record_count":30,"order_effect":"none"}}`
	marketLock := filepath.Join(f.cfg.StateDir, "market-read-control.lock")
	f.systemdRun = func(cmd Command) (CommandResult, bool) {
		if !f.locks.Owned(marketLock) || f.locks.Owned(filepath.Join(f.cfg.StateDir, "control.lock")) {
			t.Fatal("historical read ran under the wrong lock")
		}
		return CommandResult{Stdout: []byte("Response Code: 0 | PRIVATE SDK NOISE\n" + envelope + "\n")}, true
	}
	value, err := c.RunHostTool(ctx, request)
	if err != nil || value["status"] != "completed" || value["route"] != "historical" || recoveryMap(value["envelope"])["tool"] != "market" {
		t.Fatalf("value=%s err=%v", recoveryCanonical(value), err)
	}
	root := filepath.Join(f.cfg.Root, "development", "workspace", "data", "market", "shioaji")
	run := f.find("systemd-run ")
	for _, want := range []string{"--quiet --wait --pipe --collect --unit=aiql-historical-market --property=User=aiql-broker --property=Group=aiql-runtime --property=SupplementaryGroups=aiql-broker --property=MemoryMax=512M --property=CPUQuota=100% --property=RuntimeMaxSec=180", "--property=NoNewPrivileges=true --property=PrivateTmp=true --property=ProtectSystem=strict --property=ProtectHome=true", "--property=ReadWritePaths=" + root + " --property=UMask=0007 --property=ReadOnlyPaths=" + f.runtimeDir + " --property=InaccessiblePaths=-" + filepath.Dir(f.socket) + " -" + f.paper() + " --property=RestrictAddressFamilies=AF_INET AF_INET6 /usr/bin/python3 -B /usr/local/bin/historical_market.py --image " + f.image + " " + request} {
		if !strings.Contains(run, want) {
			t.Fatalf("transient service lacks %q:\n%s", want, run)
		}
	}
	if info, err := os.Lstat(root); err != nil || !info.IsDir() || info.Mode()&os.ModeSetgid == 0 || info.Mode().Perm()&0o070 != 0o070 {
		t.Fatalf("market data root: %v %v", info, err)
	}
	if len(f.installs) != 0 || f.count("docker run") != 0 {
		t.Fatalf("historical read reached the Broker: installs=%v calls=%v", f.installs, f.calls)
	}
	// A second reader fails at once instead of waiting or killing the first.
	f.cfg.Locks = &busyLocks{recoveryTestLocks: f.locks, busy: map[string]bool{"market-read-control.lock": true}}
	busy, err := NewController(f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := busy.RunHostTool(ctx, request); err == nil || PublicError(err, nil).Code != "host_tool_busy" {
		t.Fatalf("busy reader: %v", err)
	}
	f.cfg.Locks = f.locks
	// A failed worker keeps only its exit class.
	f.systemdRun = func(cmd Command) (CommandResult, bool) {
		return CommandResult{ExitCode: 2, Stderr: []byte("historical_market_PRIVATE")}, true
	}
	if _, err := c.RunHostTool(ctx, request); err == nil || PublicError(err, nil).Code != "host_tool_failed" || PublicError(err, nil).Details["exit_code"] != int64(2) {
		t.Fatalf("failed worker: %v %v", err, PublicError(err, nil).Details)
	}
	// The legacy route: the Paper image against the Host Broker socket, under
	// the control lock, after the Broker release for the image is installed
	// under the trading tick lock (no Broker call in flight is cut) and that
	// lock is released again before the Tool runs.
	f.route = "legacy"
	f.copy("SHIOAJI_API_KEY", "fixture-key")
	f.copy("SHIOAJI_SECRET_KEY", "fixture-secret")
	snapshot := hostToolRequest("broker", "snapshot")
	controlLock, tick := filepath.Join(f.cfg.StateDir, "control.lock"), filepath.Join(f.cfg.StateDir, "portfolio-runtime.lock")
	fixtureInstall := hostBrokerInstall
	hostBrokerInstall = func(ctx context.Context, cfg Config, image string) (map[string]any, error) {
		if !f.locks.Owned(tick) || !f.locks.Owned(controlLock) {
			t.Fatal("the Broker was installed for the legacy route without the tick and control locks")
		}
		return fixtureInstall(ctx, cfg, image)
	}
	defer func() { hostBrokerInstall = fixtureInstall }()
	f.runs = func(cmd Command) (CommandResult, bool) {
		if decisionArg(cmd.Args, "--name") != hostToolContainer {
			return CommandResult{}, false
		}
		if !f.locks.Owned(controlLock) {
			t.Fatal("legacy Host Tool ran without the control lock")
		}
		if f.locks.Owned(tick) {
			t.Fatal("legacy Host Tool ran holding the trading tick lock")
		}
		return CommandResult{Stdout: []byte(`{"tool":"broker","command":"snapshot","status":"ok","data":{"simulation":true}}` + "\n")}, true
	}
	value, err = c.RunHostTool(ctx, snapshot)
	if err != nil || value["route"] != "legacy" || recoveryMap(value["envelope"])["tool"] != "broker" || len(f.installs) != 1 || f.installs[0] != f.image {
		t.Fatalf("legacy: value=%s err=%v installs=%v", recoveryCanonical(value), err, f.installs)
	}
	legacy := f.find("docker run --rm --pull never --name aiql-host-tool ")
	for _, want := range []string{" --network none --memory 128m --cpus 0.5 --read-only --security-opt no-new-privileges:true --cap-drop ALL --mount type=bind,source=" + filepath.Dir(f.socket) + ",target=/run/aiql-broker,readonly --mount type=bind,source=" + filepath.Join(f.paper(), "runtime") + ",target=/var/lib/aiql ", "--tmpfs /tmp:rw,noexec,nosuid,size=16m --tmpfs /home/aiql:rw,noexec,nosuid,size=16m " + f.image + " quant-host-tool --request " + snapshot} {
		if !strings.Contains(legacy, want) {
			t.Fatalf("legacy run lacks %q:\n%s", want, legacy)
		}
	}
	if f.count("docker rm -f aiql-host-tool") != 2 {
		t.Fatalf("legacy cleanup: %v", f.calls)
	}
	// Under a Recovery Gate the legacy route stays open for the Status,
	// Reconcile and Close the Gate waits for (the gateway refuses fresh
	// exposure), but nothing restarts the Broker: it serves the Paper image
	// already or the request is refused without an install.
	if err := os.WriteFile(c.recovery.gate, []byte("{}"), 0o600); err != nil {
		t.Fatal(err)
	}
	runs := f.count("docker run --rm --pull never --name aiql-host-tool ")
	if value, err := c.RunHostTool(ctx, snapshot); err != nil || value["route"] != "legacy" || len(f.installs) != 1 || f.count("docker run --rm --pull never --name aiql-host-tool ") != runs+1 {
		t.Fatalf("gated legacy with a serving Broker: %s %v installs=%v", recoveryCanonical(value), err, f.installs)
	}
	f.brokerActive = false
	if _, err := c.RunHostTool(ctx, snapshot); err == nil || PublicError(err, nil).Code != "host_broker_unavailable" || len(f.installs) != 1 || f.count("docker run --rm --pull never --name aiql-host-tool ") != runs+1 {
		t.Fatalf("gated legacy without a Broker: %v installs=%v", err, f.installs)
	}
	f.brokerActive = true
	// A Broker already serving the Paper image is used as it is, without an
	// install, with no Gate as well.
	if err := os.Remove(c.recovery.gate); err != nil {
		t.Fatal(err)
	}
	if value, err := c.RunHostTool(ctx, snapshot); err != nil || value["route"] != "legacy" || len(f.installs) != 1 {
		t.Fatalf("serving Broker without a Gate: %s %v installs=%v", recoveryCanonical(value), err, f.installs)
	}
	if err := os.WriteFile(c.recovery.gate, []byte("{}"), 0o600); err != nil {
		t.Fatal(err)
	}
	// With Paper active the route never restarts the Broker: a failed tick
	// could start a safety close the restart would cut.
	if err := os.Remove(c.recovery.gate); err != nil {
		t.Fatal(err)
	}
	_ = os.Remove(filepath.Join(f.brokerDir, "current"))
	f.timersActive = true
	if _, err := c.RunHostTool(ctx, snapshot); err == nil || PublicError(err, nil).Code != "host_broker_unavailable" || len(f.installs) != 1 {
		t.Fatalf("legacy with Paper active: %v installs=%v", err, f.installs)
	}
	f.timersActive, f.servicesActive = false, true
	if _, err := c.RunHostTool(ctx, snapshot); err == nil || PublicError(err, nil).Code != "host_broker_unavailable" || len(f.installs) != 1 {
		t.Fatalf("legacy with a trading service running: %v installs=%v", err, f.installs)
	}
	f.servicesActive = false
	if err := os.WriteFile(c.recovery.gate, []byte("{}"), 0o600); err != nil {
		t.Fatal(err)
	}
	// A tick in flight refuses the install the route would need.
	if err := os.Remove(c.recovery.gate); err != nil {
		t.Fatal(err)
	}
	_ = os.Remove(filepath.Join(f.brokerDir, "current"))
	f.cfg.Locks = &busyLocks{recoveryTestLocks: f.locks, busy: map[string]bool{"portfolio-runtime.lock": true}}
	busy, err = NewController(f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := busy.RunHostTool(ctx, snapshot); err == nil || PublicError(err, nil).Code != "tick_in_progress" || len(f.installs) != 1 {
		t.Fatalf("legacy during a tick: %v installs=%v", err, f.installs)
	}
	f.cfg.Locks = f.locks
	if err := os.WriteFile(c.recovery.gate, []byte("{}"), 0o600); err != nil {
		t.Fatal(err)
	}
	f.route = "historical"
	f.systemdRun = func(cmd Command) (CommandResult, bool) { return CommandResult{Stdout: []byte(envelope + "\n")}, true }
	if _, err := c.RunHostTool(ctx, request); err != nil {
		t.Fatalf("gated historical: %v", err)
	}
	assertPaperUntouched(t, f)
	f.assertNoPrivateOutput()
}

func TestStatusWithoutAnActiveContextStillShowsTheHostAndStaysUnknown(t *testing.T) {
	f, c, _, _ := hostActionsHost(t)
	ctx := context.Background()
	// A fresh host before its first migrate-daily, or one whose Context
	// safe-close retired, has no Runtime Context to observe.
	if err := os.Remove(c.recovery.contextPath); err != nil && !os.IsNotExist(err) {
		t.Fatal(err)
	}
	state, err := c.Status(ctx)
	host := recoveryMap(state["host"])
	if err != nil || state["status"] != "unknown" || state["reason"] != "portfolio_context_unavailable" || state["safe_for_resume"] != false || state["simulation"] != true || state["live_effect"] != "none" || state["control_plane_verified"] != false || state["runtime_started"] != false || state["full_cycle_completed"] != false || recoveryMap(host["containers"])["paper"] == nil {
		t.Fatalf("status: %s %v", recoveryCanonical(state), err)
	}
	if _, ok := state["alerts_pending"]; !ok {
		t.Fatalf("alerts missing: %s", recoveryCanonical(state))
	}
	// The Gate and the trading units are shown without a Program, so a
	// missing Context never hides an enabled timer or a standing Gate.
	if timers, ok := state["timers"].(recoveryUnits); !ok || len(timers) == 0 || state["gate_present"] != false {
		t.Fatalf("timers or Gate missing: %s", recoveryCanonical(state))
	}
	if err := os.WriteFile(c.recovery.gate, []byte("{}"), 0o600); err != nil {
		t.Fatal(err)
	}
	if state, err = c.Status(ctx); err != nil || state["gate_present"] != true || state["safe_for_resume"] != false {
		t.Fatalf("gate: %s %v", recoveryCanonical(state), err)
	}
	if err := os.Remove(c.recovery.gate); err != nil {
		t.Fatal(err)
	}
	// A docker that does not answer for the Live skeleton leaves it unknown,
	// never reported as stopped.
	base := c.cfg.Runner
	c.cfg.Runner = recoveryTestRunner(func(ctx context.Context, cmd Command) (CommandResult, error) {
		text := strings.Join(append([]string{cmd.Name}, cmd.Args...), " ")
		if strings.HasPrefix(text, "docker inspect") && strings.HasSuffix(text, " aiql-live") || strings.HasPrefix(text, "docker ps -a --filter name=^/aiql-live$") {
			return CommandResult{ExitCode: 1, Stderr: []byte("Cannot connect to the Docker daemon")}, nil
		}
		return base.Run(ctx, cmd)
	})
	host = c.hostStatus(ctx)
	if live := recoveryMap(recoveryMap(host["containers"])["live"]); live["state"] != "unknown" || host["live_skeleton_stopped"] != false {
		t.Fatalf("unanswered live inspect: %s", recoveryCanonical(host))
	}
	c.cfg.Runner = base
	// A pending Runtime command still marks the terminal unknown.
	if err := os.WriteFile(filepath.Join(c.recovery.host, "runtime-command.pending.json"), []byte("{}"), 0o600); err != nil {
		t.Fatal(err)
	}
	if state, err = c.Status(ctx); err != nil || state["runtime_terminal"] != "unknown" || state["safe_for_resume"] != false {
		t.Fatalf("pending runtime command: %s %v", recoveryCanonical(state), err)
	}
	assertPaperUntouched(t, f)
}

func TestStageLiveFollowsTheHealthyPaperImageAndNeverStartsLive(t *testing.T) {
	f, _, d, _ := hostActionsHost(t)
	ctx := context.Background()
	value, err := d.StageLive(ctx)
	if err != nil || value["status"] != "live_skeleton_staged" || value["state"] != "created" || value["image"] != f.image || value["live_effect"] != "none" {
		t.Fatalf("value=%s err=%v", recoveryCanonical(value), err)
	}
	create := f.find("docker create --pull never --name aiql-live ")
	if !strings.Contains(create, " --restart no --memory 512m ") || !strings.HasSuffix(create, " "+f.image) || strings.Contains(create, "aiql-broker") || strings.Contains(create, "SHIOAJI") || f.count("docker start aiql-live") != 0 {
		t.Fatalf("live skeleton: %s\ncalls=%v", create, f.calls)
	}
	if pointer, _ := deploymentPointer(f.cfg, "live"); pointer != f.image {
		t.Fatalf("live pointer %q", pointer)
	}
	// Bootstrap leaves exactly this state: a Live pointer and a skeleton that
	// never ran, so it has no database. Restaging it still works.
	if recoveryExists(filepath.Join(f.cfg.Root, "live", "runtime", "runtime.sqlite3")) {
		t.Fatal("the never-started Live skeleton has a database")
	}
	value, err = d.StageLive(ctx)
	if err != nil || value["status"] != "live_skeleton_staged" || value["image"] != f.image || f.count("docker start aiql-live") != 0 || f.count("docker create --pull never --name aiql-live ") != 2 {
		t.Fatalf("restage after bootstrap: value=%s err=%v", recoveryCanonical(value), err)
	}
	// A Live that once ran, or that left a SQLite sidecar or a chain record,
	// and now has no database is refused: no fresh database may hide the loss.
	// A skeleton docker reports started is refused and leaves the host's
	// record that Live ran, which then refuses every later restage.
	f.containers["aiql-live"] = "exited"
	if _, err := d.StageLive(ctx); err == nil || PublicError(err, nil).Code != "live_skeleton_ran" || !recoveryExists(liveRanPath(f.cfg)) {
		t.Fatalf("live that ran: %v", err)
	}
	f.containers["aiql-live"] = "created"
	if _, err := d.StageLive(ctx); err == nil || PublicError(err, nil).Code != "live_skeleton_ran" {
		t.Fatalf("live recorded as having run: %v", err)
	}
	if err := os.Remove(liveRanPath(f.cfg)); err != nil {
		t.Fatal(err)
	}
	sidecar := filepath.Join(f.cfg.Root, "live", "runtime", "runtime.sqlite3-wal")
	if err := os.MkdirAll(filepath.Dir(sidecar), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(sidecar, []byte("wal"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := d.StageLive(ctx); err == nil || PublicError(err, nil).Code != "live_skeleton_ran" {
		t.Fatalf("live with a sidecar: %v", err)
	}
	if err := os.Remove(sidecar); err != nil {
		t.Fatal(err)
	}
	if f.count("docker create --pull never --name aiql-live ") != 2 {
		t.Fatalf("refused restagings created a skeleton: %v", f.calls)
	}
	// A skeleton docker no longer has (a failed create, or removed by hand)
	// with no sign that it ran is restaged.
	delete(f.containers, "aiql-live")
	if value, err = d.StageLive(ctx); err != nil || value["status"] != "live_skeleton_staged" || f.count("docker create --pull never --name aiql-live ") != 3 || f.count("docker start aiql-live") != 0 {
		t.Fatalf("restage of an absent skeleton: %s %v", recoveryCanonical(value), err)
	}
	// Paper must run the current image healthily, and no Recovery Gate may stand.
	f.health = []string{"running starting"}
	if _, err := d.StageLive(ctx); err == nil || PublicError(err, nil).Code != "paper_container_unhealthy" {
		t.Fatalf("unhealthy paper: %v", err)
	}
	f.runningImage = f.other
	if _, err := d.StageLive(ctx); err == nil || PublicError(err, nil).Code != "paper_image_mismatch" {
		t.Fatalf("other image: %v", err)
	}
	f.runningImage = ""
	if err := os.WriteFile(d.gate, []byte("{}"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := d.StageLive(ctx); err == nil || PublicError(err, nil).Code != "recovery_gate_present" {
		t.Fatalf("gated: %v", err)
	}
	if f.count("docker create --pull never --name aiql-live ") != 3 {
		t.Fatalf("refused stagings created a skeleton: %v", f.calls)
	}
	if err := os.Remove(d.gate); err != nil {
		t.Fatal(err)
	}
	// A Live with its own database is restaged in place, and the container
	// about to be removed leaves the record that Live ran before docker rm.
	if recoveryExists(liveRanPath(f.cfg)) {
		t.Fatal("record before a Live ran")
	}
	if err := os.WriteFile(filepath.Join(f.cfg.Root, "live", "runtime", "runtime.sqlite3"), []byte("live"), 0o600); err != nil {
		t.Fatal(err)
	}
	f.containers["aiql-live"] = "created"
	f.commandHook = func(text string) {
		if text == "docker rm -f aiql-live" && !recoveryExists(liveRanPath(f.cfg)) {
			t.Fatal("Live container removed before the record that it ran")
		}
	}
	if value, err = d.StageLive(ctx); err != nil || value["status"] != "live_skeleton_staged" || f.count("docker start aiql-live") != 0 || !recoveryExists(liveRanPath(f.cfg)) {
		t.Fatalf("restage of a Live with a database: %s %v", recoveryCanonical(value), err)
	}
	f.commandHook = nil
}

// A Live skeleton that never started and never had a database leaves no
// record when it is restaged; one docker reports started does, before rm.
func TestRecordLiveRanNamesOnlyALiveThatStartedOrHasADatabase(t *testing.T) {
	f, _, d, _ := hostActionsHost(t)
	ctx := context.Background()
	database := filepath.Join(f.cfg.Root, "live", "runtime", "runtime.sqlite3")
	f.containers["aiql-live"] = "created"
	if err := d.recordLiveRan(ctx, "aiql-live", database); err != nil || recoveryExists(liveRanPath(f.cfg)) {
		t.Fatalf("a never-started skeleton was recorded as having run: %v", err)
	}
	f.containers["aiql-live"] = "exited"
	if err := d.recordLiveRan(ctx, "aiql-live", database); err != nil || !recoveryExists(liveRanPath(f.cfg)) {
		t.Fatalf("a Live that started was not recorded: %v", err)
	}
	if err := os.Remove(liveRanPath(f.cfg)); err != nil {
		t.Fatal(err)
	}
	// A Live docker lists but cannot inspect is never removed by a restage.
	f.containers["aiql-live"] = "created"
	f.psNames = "aiql-live"
	base := f.cfg.Runner
	f.cfg.Runner = recoveryTestRunner(func(ctx context.Context, cmd Command) (CommandResult, error) {
		if cmd.Name == "docker" && strings.Join(cmd.Args, " ") == "inspect --format {{.State.StartedAt}} aiql-live" {
			return CommandResult{ExitCode: 1, Stderr: []byte("Error response from daemon")}, nil
		}
		return base.Run(ctx, cmd)
	})
	unknown, err := NewDeployment(f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := unknown.StageLive(ctx); err == nil || PublicError(err, nil).Code != "paper_live_state_unknown" || f.count("docker rm -f aiql-live") != 0 || recoveryExists(liveRanPath(f.cfg)) {
		t.Fatalf("restage of a Live docker cannot inspect: %v calls=%v", err, f.calls)
	}
}

func TestConfigurationMountsListTheBoundConfigurationOrNothing(t *testing.T) {
	f, _, d, _ := hostActionsHost(t)
	value, err := d.ConfigurationMounts()
	if err != nil || value["status"] != "ok" {
		t.Fatalf("value=%s err=%v", recoveryCanonical(value), err)
	}
	if rows, _ := value["mounts"].([]any); len(rows) != 0 {
		t.Fatalf("mounts without a pointer: %v", rows)
	}
	// A pointer that is a link or names a changed candidate is refused, never
	// followed.
	if err := os.Symlink(filepath.Join(f.root, "etc/hostname"), d.pointer); err != nil {
		t.Fatal(err)
	}
	if _, err := d.ConfigurationMounts(); err == nil || PublicError(err, nil).Code != "paper_configuration_pointer_invalid" {
		t.Fatalf("linked pointer: %v", err)
	}
	if err := os.Remove(d.pointer); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(d.pointer, recoveryCanonical(recoveryObject{"candidate": "release-1/" + strings.Repeat("a", 32), "request_sha256": strings.Repeat("0", 64)}), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := d.ConfigurationMounts(); err == nil || PublicError(err, nil).Code != "paper_configuration_pointer_changed" {
		t.Fatalf("changed candidate: %v", err)
	}
}

func TestHostStatusReportsContainersUnitsDashboardAndControlIdentity(t *testing.T) {
	f, c, _, endpoint := hostActionsHost(t)
	ctx := context.Background()
	if _, err := hostBrokerInstall(ctx, f.cfg, f.image); err != nil {
		t.Fatal(err)
	}
	paths := dashboardPaths(f.cfg)
	if err := os.MkdirAll(filepath.Dir(paths.runner), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(paths.runner, []byte("#!/bin/bash\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	f.dashboardActive = true
	f.exec = func(cmd Command) (CommandResult, bool) {
		if len(cmd.Args) > 4 && cmd.Args[1] == f.cfg.Paper && cmd.Args[3] == "-c" {
			return CommandResult{Stdout: []byte("runtime_events=1 cycles=1 schedule_runs=1 alerts=1 journal_mode=wal wal=1 shm=0\n")}, true
		}
		return CommandResult{}, false
	}
	host := c.hostStatus(ctx)
	containers := recoveryMap(host["containers"])
	if paper := recoveryMap(containers["paper"]); paper["state"] != "running" || paper["health"] != "healthy" || paper["container"] != f.cfg.Paper {
		t.Fatalf("paper row: %s", recoveryCanonical(host))
	}
	if live := recoveryMap(containers["live"]); live["state"] != "created" || live["health"] != "stopped" || host["live_skeleton_stopped"] != true {
		t.Fatalf("live row: %s", recoveryCanonical(host))
	}
	// A paused or restarting Live still holds a process: never a stopped skeleton.
	for _, state := range []string{"paused", "restarting", "running"} {
		f.containers["aiql-live"] = state
		if again := c.hostStatus(ctx); again["live_skeleton_stopped"] != false {
			t.Fatalf("live %s reported stopped: %s", state, recoveryCanonical(again))
		}
	}
	f.containers["aiql-live"] = "created"
	if development := recoveryMap(containers["development"]); development["state"] != "absent" {
		t.Fatalf("development row: %s", recoveryCanonical(host))
	}
	if broker := recoveryMap(host["host_broker"]); broker["active"] != true || broker["release"] != f.image {
		t.Fatalf("broker row: %s", recoveryCanonical(host))
	}
	control := recoveryMap(host["control"])
	if control["bundle_sha256"] != strings.Repeat("b", 64) || !recoverySHA.MatchString(recoveryString(control, "binary_sha256")) {
		t.Fatalf("control row: %s", recoveryCanonical(host))
	}
	units := recoveryMap(host["units"])
	if recoveryMap(units[dashboardUnit])["ActiveState"] != "active" || recoveryMap(units["aiql-daily-review.timer"])["ActiveState"] != "inactive" || recoveryMap(units["aiql-daily-review.timer"])["Result"] != "success" {
		t.Fatalf("units: %s", recoveryCanonical(units))
	}
	dashboard := recoveryMap(host["dashboard"])
	health := recoveryMap(dashboard["health"])
	if health["healthy"] != true || health["reachable"] != true || health["configuration"] != "available" || dashboard["journal_reason"] != "none" {
		t.Fatalf("dashboard health: %s", recoveryCanonical(dashboard))
	}
	files := recoveryMap(dashboard["files"])
	if files["runner"] != "present" || files["unit"] != "absent" {
		t.Fatalf("dashboard files: %s", recoveryCanonical(files))
	}
	if kib, ok := files["root_avail_kib"].(int64); !ok || kib <= 0 {
		t.Fatalf("free space: %s", recoveryCanonical(files))
	}
	if schema := recoveryMap(dashboard["database"]); schema["runtime_events"] != "1" || schema["journal_mode"] != "wal" || schema["shm"] != "0" {
		t.Fatalf("schema: %s", recoveryCanonical(dashboard))
	}
	if recorder := recoveryMap(host["diagnostics_recorder"]); recorder["present"] != true || !recoverySHA.MatchString(recoveryString(recorder, "sha256")) {
		t.Fatalf("recorder: %s", recoveryCanonical(host))
	}
	// An unhealthy Dashboard is classified from its journal, a Paper container
	// that does not answer leaves the schema unavailable, and a running Live
	// skeleton is reported.
	endpoint.down = true
	f.dashboardActive = false
	f.journal = "aiql-dashboard-runner: the OAuth secret file is missing or empty (No such file or directory)\n"
	f.exec = nil
	f.containers["aiql-live"] = "running"
	host = c.hostStatus(ctx)
	dashboard = recoveryMap(host["dashboard"])
	if recoveryMap(dashboard["health"])["healthy"] != false || dashboard["journal_reason"] != "path_missing" || dashboard["database"] != "unavailable" || host["live_skeleton_stopped"] != false {
		t.Fatalf("unhealthy dashboard: %s", recoveryCanonical(host))
	}
	if dashboardJournalReason("x\ndashboard data source is unavailable\nPermission denied\n") != "permission_denied" || dashboardJournalReason("") != "none" {
		t.Fatal("journal classification")
	}
	f.assertNoPrivateOutput()
}

// A unit query that fails, or that leaves a unit unanswered, marks that unit
// unknown instead of inventing a state; the status never fails over it.
func TestHostUnitsMarkEveryUnansweredUnitUnknown(t *testing.T) {
	names := []string{"aiql-daily-review.timer", dashboardUnit}
	failing := Config{Runner: recoveryTestRunner(func(context.Context, Command) (CommandResult, error) {
		return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SYSTEMD_TRACE")}, nil
	})}
	units := hostUnits(context.Background(), failing, names)
	for _, name := range names {
		if recoveryMap(units[name])["LoadState"] != "unknown" {
			t.Fatalf("%s after a failed query: %s", name, recoveryCanonical(units))
		}
	}
	partial := Config{Runner: recoveryTestRunner(func(_ context.Context, c Command) (CommandResult, error) {
		if c.Name != "systemctl" || c.Args[0] != "show" || !recoveryHas(c.Args, "--property=Id,LoadState,UnitFileState,ActiveState,Result,ExecMainStatus,ActiveEnterTimestamp,InactiveEnterTimestamp") {
			t.Fatalf("unexpected unit query %v", c.Args)
		}
		return CommandResult{ExitCode: 4, Stdout: []byte("Id=" + dashboardUnit + "\nLoadState=loaded\nActiveState=active\nResult=success\nExecMainStatus=0\n\nId=aiql-foreign.service\nLoadState=loaded\n")}, nil
	})}
	units = hostUnits(context.Background(), partial, names)
	if recoveryMap(units[dashboardUnit])["ActiveState"] != "active" || recoveryMap(units["aiql-daily-review.timer"])["LoadState"] != "unknown" || units["aiql-foreign.service"] != nil {
		t.Fatalf("partial answer: %s", recoveryCanonical(units))
	}
	// A failed query never mutates a unit: show and is-active are the only verbs.
	for _, source := range []string{"host_status.go", "observe.go", "recovery_wake.go"} {
		raw, err := os.ReadFile(source)
		if err != nil {
			t.Fatal(err)
		}
		for _, verb := range []string{`"systemctl", "enable"`, `"systemctl", "disable"`, `"systemctl", "start"`, `"systemctl", "stop"`, `"systemctl", "restart"`, `{"enable"`, `{"disable"`, `{"restart"`} {
			if strings.Contains(string(raw), verb) {
				t.Fatalf("%s mutates a unit: %s", source, verb)
			}
		}
	}
}
