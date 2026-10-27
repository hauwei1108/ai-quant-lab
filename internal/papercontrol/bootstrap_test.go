package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestBootstrapHostCreatesTheAccountsAndTheDirectoryLayoutOnce(t *testing.T) {
	f := newHostFixture(t)
	home := f.cfg.Configuration["broker_home"]
	result, err := BootstrapHost(context.Background(), f.cfg)
	if err != nil || result["status"] != "host_prepared" || result["directories"] != 32 || result["transaction_authority"] != false {
		t.Fatalf("result=%v err=%v", result, err)
	}
	if created, _ := result["accounts_created"].([]string); strings.Join(created, ",") != "aiql-runtime,aiql-broker group,aiql-broker user" {
		t.Fatalf("accounts=%v", result["accounts_created"])
	}
	paper := filepath.Join(f.cfg.Root, "paper")
	for _, want := range []string{"groupadd --gid 10001 aiql-runtime", "groupadd --gid 10002 aiql-broker", "useradd --uid 10002 --gid aiql-broker --groups aiql-runtime --home-dir " + home + " --shell /sbin/nologin --system aiql-broker", "chgrp -R aiql-runtime " + paper, "chmod -R g+rwX " + paper} {
		if f.count(want) != 1 {
			t.Fatalf("missing %q in %v", want, f.calls)
		}
	}
	for path, mode := range map[string]os.FileMode{f.cfg.Root: 0o755, filepath.Join(f.cfg.Root, "deployments"): 0o700, f.cfg.StateDir: 0o710, home: 0o700, filepath.Join(f.brokerDir, "releases"): 0o755, paper: 0o755, filepath.Join(paper, "runtime"): 0o755, filepath.Join(paper, "exports"): 0o755, filepath.Join(paper, "workspace", "qa"): 0o755, filepath.Join(f.cfg.Root, "live", "workspace", "automation"): 0o755, filepath.Join(f.cfg.Root, "development", "runtime"): 0o755} {
		info, err := os.Lstat(path)
		if err != nil || !info.IsDir() || info.Mode().Perm() != mode {
			t.Fatalf("%s: %v %v", path, info, err)
		}
	}
	owned := map[string]chownRecord{}
	for _, record := range f.chowns {
		owned[record.path] = record
	}
	for path, want := range map[string]chownRecord{f.cfg.StateDir: {uid: 0, gid: 10002}, home: {uid: 10002, gid: 10002}, paper: {uid: 10001, gid: 10001}, filepath.Join(f.cfg.Root, "deployments"): {uid: 0, gid: 0}} {
		if got := owned[path]; got.uid != want.uid || got.gid != want.gid {
			t.Fatalf("%s owned by %v", path, got)
		}
	}
	// Running it again changes nothing: the accounts exist and the layout stands.
	f.calls = nil
	again, err := BootstrapHost(context.Background(), f.cfg)
	if err != nil || len(again["accounts_created"].([]string)) != 0 || f.count("groupadd") != 0 || f.count("useradd") != 0 {
		t.Fatalf("again=%v err=%v calls=%v", again, err, f.calls)
	}
	f.privileged = false
	if _, err := BootstrapHost(context.Background(), f.cfg); err == nil || PublicError(err, nil).Code != "bootstrap_root_required" {
		t.Fatalf("unprivileged bootstrap accepted: %v", err)
	}
}

func TestBootstrapHostFailsClosedWhenAToolIsMissingOrAPathIsNotADirectory(t *testing.T) {
	f := newHostFixture(t)
	f.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
		if c.Name == "docker" && c.Args[0] == "version" {
			return CommandResult{ExitCode: 1, Stderr: []byte("Cannot connect to the Docker daemon")}, nil
		}
		return f.run(ctx, c)
	})
	if _, err := BootstrapHost(context.Background(), f.cfg); err == nil || PublicError(err, nil).Code != "bootstrap_docker_unavailable" || f.count("groupadd") != 0 {
		t.Fatalf("host without docker prepared: %v %v", err, f.calls)
	}
	// Python is named before its version, and the version before venv: the
	// Host Broker venv installs offline from wheels for CPython 3.9 to 3.13.
	for missing, code := range map[string]string{
		"--version":              "bootstrap_python_unavailable",
		"sys.version_info[:2]":   "bootstrap_python_version_unsupported",
		"import ensurepip, venv": "bootstrap_python_venv_unavailable",
	} {
		f.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
			if c.Name == "python3" && strings.Contains(strings.Join(c.Args, " "), missing) {
				return CommandResult{ExitCode: 1}, nil
			}
			return f.run(ctx, c)
		})
		if _, err := BootstrapHost(context.Background(), f.cfg); err == nil || PublicError(err, nil).Code != code || f.count("groupadd") != 0 {
			t.Fatalf("python probe %q: %v", missing, err)
		}
	}
	f.cfg.Runner = recoveryTestRunner(f.run)
	if err := os.MkdirAll(filepath.Dir(f.cfg.StateDir), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(f.root, f.cfg.StateDir); err != nil {
		t.Fatal(err)
	}
	if _, err := BootstrapHost(context.Background(), f.cfg); err == nil || PublicError(err, nil).Code != "bootstrap_directory_invalid" {
		t.Fatalf("symlinked state directory accepted: %v", err)
	}
}

func bootstrapContext(image string, changes map[string]any) []byte {
	value := map[string]any{"daily_context_schema_version": 1, "context_id": "paper-daily-selection", "task_id": "paper-daily-selection-local", "mode": "paper", "status": "active", "product": "TMF", "execution_session": "day", "maximum_total_contracts": 1, "maximum_planned_loss_twd": 4000, "not_before": "2026-10-23T00:00:00+08:00", "expires_at": "2026-12-31T15:00:00+08:00", "operational_release_id": "local-2026-10-23", "exact_image_digest": image, "decision_sha256": strings.Repeat("d", 64), "roster_reference": map[string]any{"path": "workspace/automation/runtime-control/rosters/local.json", "sha256": strings.Repeat("e", 64)}, "plan_reference": map[string]any{"path": "workspace/automation/definitions/paper-day-plan-3.0.0.yaml", "sha256": strings.Repeat("f", 64)}, "simulation": true, "live_effect": "none"}
	for key, change := range changes {
		if change == nil {
			delete(value, key)
			continue
		}
		value[key] = change
	}
	return recoveryCanonical(value)
}

func TestBootstrapInstallsTheFirstPaperFromOneLocalImageWithTimersDisabled(t *testing.T) {
	f := newHostFixture(t)
	f.secret("SHIOAJI_API_KEY", "PRIVATE_API_KEY_VALUE")
	f.secret("SHIOAJI_SECRET_KEY", "PRIVATE_SECRET_KEY_VALUE")
	f.secret("FINMIND_TOKEN", "PRIVATE_FINMIND_VALUE")
	f.unit()
	contextPath := filepath.Join(f.root, "owner", "daily-context.json")
	if err := os.MkdirAll(filepath.Dir(contextPath), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(contextPath, bootstrapContext(f.image, nil), 0o600); err != nil {
		t.Fatal(err)
	}
	// A stale record of an Owner's stop (from a host restored onto this one)
	// is superseded by the Paper this install starts.
	if err := os.MkdirAll(f.cfg.StateDir, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(ownerStoppedPath(f.cfg), []byte("stale\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	result, err := Bootstrap(context.Background(), f.cfg, f.image, contextPath)
	if recoveryExists(ownerStoppedPath(f.cfg)) {
		t.Fatal("the started Paper kept an earlier Owner stop")
	}
	if err != nil || result["status"] != "bootstrapped" || result["image"] != f.image || result["paper_container"] != "aiql-operational" || result["live_skeleton"] != "created" || result["shioaji_version"] != "1.7.7" || result["initial_context"] != "installed" || result["timers"] != "disabled" || result["transaction_authority"] != false {
		t.Fatalf("result=%v err=%v", result, err)
	}
	if secrets, _ := result["secrets"].(map[string]any); len(secrets) != 3 || secrets["FINMIND_TOKEN"] != "present" {
		t.Fatalf("secrets=%v", result["secrets"])
	}
	// The Broker is installed for the probe and the Paper container, never stopped.
	if strings.Join(f.installs, ",") != f.image+","+f.image || f.stops != 0 {
		t.Fatalf("installs=%v stops=%d", f.installs, f.stops)
	}
	for _, name := range []string{"SHIOAJI_API_KEY", "SHIOAJI_SECRET_KEY", "FINMIND_TOKEN"} {
		if info, err := os.Stat(filepath.Join(f.runtimeDir, name)); err != nil || info.Mode().Perm() != 0o400 {
			t.Fatalf("tmpfs copy %s: %v %v", name, info, err)
		}
	}
	installed := filepath.Join(f.cfg.Root, "paper", "runtime", "agent-paper-runtime-context.json")
	if info, err := os.Stat(installed); err != nil || info.Mode().Perm() != 0o640 {
		t.Fatalf("context %v %v", info, err)
	}
	if raw, _ := os.ReadFile(installed); string(raw) != string(bootstrapContext(f.image, nil)) {
		t.Fatal("context rewritten on the way in")
	}
	ownedContext := false
	for _, record := range f.chowns {
		if strings.HasPrefix(record.path, filepath.Join(filepath.Dir(installed), ".agent-paper-runtime-context.json.")) && record.uid == runtimeImageUID && record.gid == runtimeImageUID {
			ownedContext = true
		}
	}
	if !ownedContext {
		t.Fatalf("context not owned by the Runtime user: %v", f.chowns)
	}
	for _, environment := range []string{"paper", "live"} {
		if raw, _ := os.ReadFile(filepath.Join(f.cfg.Root, "deployments", environment+".current")); string(raw) != f.image+"\n" {
			t.Fatalf("%s pointer %q", environment, raw)
		}
	}
	if f.containers["aiql-operational"] != "running" || f.containers["aiql-live"] != "created" {
		t.Fatalf("containers=%v", f.containers)
	}
	if _, err := os.Stat(filepath.Join(f.cfg.Root, "deployments", "paper.host-broker-required")); err != nil {
		t.Fatal(err)
	}
	for _, call := range f.calls {
		if strings.HasPrefix(call, "systemctl enable") || strings.HasPrefix(call, "systemctl start") || strings.Contains(call, "PRIVATE_") || strings.Contains(call, "docker pull") {
			t.Fatal("bootstrap touched a timer, leaked a secret or pulled", call)
		}
	}
	if _, err := Bootstrap(context.Background(), f.cfg, f.image, ""); err == nil || PublicError(err, nil).Code != "bootstrap_already_installed" {
		t.Fatalf("second bootstrap accepted: %v", err)
	}
}

func TestBootstrapRefusesAHostThatAlreadyHasAPaperOrLacksTheControlBundle(t *testing.T) {
	prepared := func(t *testing.T) *hostFixture {
		f := newHostFixture(t)
		f.secret("SHIOAJI_API_KEY", "PRIVATE_API_KEY_VALUE")
		f.secret("SHIOAJI_SECRET_KEY", "PRIVATE_SECRET_KEY_VALUE")
		return f
	}
	f := prepared(t)
	if _, err := Bootstrap(context.Background(), f.cfg, f.image, ""); err == nil || PublicError(err, nil).Code != "bootstrap_control_not_installed" || len(f.calls) != 0 {
		t.Fatalf("host without the control bundle accepted: %v %v", err, f.calls)
	}
	// The command line requires the first daily Context: every later candidate
	// derives from the active one, so a host bootstrapped without it could never
	// be activated, and bootstrap cannot run twice.
	c, err := NewController(f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	for _, args := range [][]string{{"bootstrap", f.image}, {"bootstrap", f.image, ""}} {
		if _, err := c.Execute(context.Background(), args); err == nil || PublicError(err, nil).Code != "bootstrap_context_required" || len(f.calls) != 0 {
			t.Fatalf("bootstrap %v without a Context: %v %v", args, err, f.calls)
		}
	}
	f.unit()
	f.pointer("paper", f.image)
	if _, err := Bootstrap(context.Background(), f.cfg, f.image, ""); err == nil || PublicError(err, nil).Code != "bootstrap_already_installed" || len(f.calls) != 0 {
		t.Fatalf("host with a Paper pointer accepted: %v %v", err, f.calls)
	}
	f = prepared(t)
	f.unit()
	f.psNames = "aiql-operational"
	if _, err := Bootstrap(context.Background(), f.cfg, f.image, ""); err == nil || PublicError(err, nil).Code != "bootstrap_already_installed" || len(f.installs) != 0 {
		t.Fatalf("host with a Paper container accepted: %v", err)
	}
	f.psNames = ""
	f.privileged = false
	if _, err := Bootstrap(context.Background(), f.cfg, f.image, ""); err == nil || PublicError(err, nil).Code != "bootstrap_root_required" {
		t.Fatalf("unprivileged bootstrap accepted: %v", err)
	}
	f.privileged = true
	if _, err := Bootstrap(context.Background(), f.cfg, "latest", ""); err == nil || PublicError(err, nil).Code != "paper_image_invalid" {
		t.Fatalf("tag accepted: %v", err)
	}
	// A Context for another image is refused before any secret is copied.
	contextPath := filepath.Join(f.root, "daily-context.json")
	if err := os.WriteFile(contextPath, bootstrapContext(f.other, nil), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := Bootstrap(context.Background(), f.cfg, f.image, contextPath); err == nil || PublicError(err, nil).Code != "bootstrap_context_invalid" || len(f.installs) != 0 {
		t.Fatalf("foreign context accepted: %v", err)
	}
	if entries, _ := os.ReadDir(f.runtimeDir); len(entries) != 0 {
		t.Fatalf("secrets copied before the context check: %v", entries)
	}
	if _, err := Bootstrap(context.Background(), f.cfg, f.image, filepath.Join(f.root, "missing.json")); err == nil || PublicError(err, nil).Code != "bootstrap_context_invalid" {
		t.Fatalf("missing context accepted: %v", err)
	}
}

func TestBootstrapContextPreflightMirrorsTheRuntimeScope(t *testing.T) {
	image := recoveryTestImage
	now := time.Date(2026, 10, 23, 9, 0, 0, 0, time.UTC)
	if err := bootstrapContextValid(bootstrapContext(image, nil), image, now); err != nil {
		t.Fatal(err)
	}
	for name, changes := range map[string]map[string]any{
		"schema":             {"daily_context_schema_version": 2},
		"context_id":         {"context_id": "paper-trial"},
		"task_id":            {"task_id": "bad id!"},
		"mode":               {"mode": "live"},
		"status":             {"status": "paused"},
		"product":            {"product": "TXF"},
		"session":            {"execution_session": "night"},
		"contracts":          {"maximum_total_contracts": 2},
		"loss":               {"maximum_planned_loss_twd": 5000},
		"simulation":         {"simulation": false},
		"live_effect":        {"live_effect": "paper"},
		"release":            {"operational_release_id": nil},
		"image":              {"exact_image_digest": "sha256:" + strings.Repeat("c", 64)},
		"window":             {"expires_at": "2026-10-22T15:00:00+08:00"},
		"expired":            {"not_before": "2026-01-01T00:00:00+08:00", "expires_at": "2026-10-23T08:00:00+08:00"},
		"unknown_field":      {"transaction_authority": true},
		"missing_not_before": {"not_before": nil},
	} {
		if err := bootstrapContextValid(bootstrapContext(image, changes), image, now); err == nil || PublicError(err, nil).Code != "bootstrap_context_invalid" {
			t.Fatalf("%s accepted: %v", name, err)
		}
	}
	for _, raw := range [][]byte{nil, []byte("{"), append([]byte{0xef, 0xbb, 0xbf}, bootstrapContext(image, nil)...), append(bootstrapContext(image, nil), []byte("{}")...)} {
		if err := bootstrapContextValid(raw, image, now); err == nil {
			t.Fatalf("malformed context accepted: %q", raw)
		}
	}
}

func TestBootstrapHostRefusesAHostThatAlreadyRunsPaperOrAForeignBrokerAccount(t *testing.T) {
	f := newHostFixture(t)
	f.pointer("paper", f.image)
	if _, err := BootstrapHost(context.Background(), f.cfg); err == nil || PublicError(err, nil).Code != "bootstrap_already_installed" || f.count("groupadd") != 0 || len(f.chowns) != 0 {
		t.Fatalf("installed host re-laid out: %v %v", err, f.calls)
	}
	if err := os.Remove(filepath.Join(f.cfg.Root, "deployments", "paper.current")); err != nil {
		t.Fatal(err)
	}
	f.psNames = "aiql-operational"
	if _, err := BootstrapHost(context.Background(), f.cfg); err == nil || PublicError(err, nil).Code != "bootstrap_already_installed" || len(f.chowns) != 0 {
		t.Fatalf("host with a Paper container re-laid out: %v", err)
	}
	f.psNames = ""
	secretsLookup = func(string) (int, int, error) { return 10005, 10002, nil }
	if _, err := BootstrapHost(context.Background(), f.cfg); err == nil || PublicError(err, nil).Code != "bootstrap_broker_account_mismatch" {
		t.Fatalf("foreign aiql-broker uid accepted: %v", err)
	}
	for _, record := range f.chowns {
		if record.uid == brokerUID {
			t.Fatalf("a directory was handed to uid %d although the account is not aiql-broker: %v", brokerUID, record)
		}
	}
}

func TestBootstrapFailureLeavesAnEmptyHostThatCanBeBootstrappedAgain(t *testing.T) {
	f := newHostFixture(t)
	f.secret("SHIOAJI_API_KEY", "PRIVATE_API_KEY_VALUE")
	f.secret("SHIOAJI_SECRET_KEY", "PRIVATE_SECRET_KEY_VALUE")
	f.unit()
	contextPath := filepath.Join(f.root, "daily-context.json")
	if err := os.WriteFile(contextPath, bootstrapContext(f.image, nil), 0o600); err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 30; i++ {
		f.health = append(f.health, "running unhealthy")
	}
	if _, err := Bootstrap(context.Background(), f.cfg, f.image, contextPath); err == nil || PublicError(err, nil).Code != "paper_container_unhealthy" {
		t.Fatalf("unhealthy first Paper accepted: %v", err)
	}
	// Nothing of the attempt stays: no pointer, marker or Context, no container,
	// and the Broker is stopped as after a probe on an empty host.
	for _, name := range []string{"paper.current", "paper.previous", "live.current", "paper.host-broker-required"} {
		if _, err := os.Lstat(filepath.Join(f.cfg.Root, "deployments", name)); !os.IsNotExist(err) {
			t.Fatal("left behind", name)
		}
	}
	if _, err := os.Lstat(filepath.Join(f.cfg.Root, "paper", "runtime", "agent-paper-runtime-context.json")); !os.IsNotExist(err) {
		t.Fatal("Context left behind")
	}
	if _, err := os.Lstat(filepath.Join(f.cfg.Root, "paper", "workspace", ".seeded-from-image")); !os.IsNotExist(err) {
		t.Fatal("seed marker left behind")
	}
	if f.count("docker rm -f aiql-operational") < 2 || f.count("docker rm -f aiql-live") != 1 || f.stops != 1 {
		t.Fatalf("cleanup incomplete: calls=%v stops=%d", f.calls, f.stops)
	}
	f.health, f.calls, f.installs, f.stops = nil, nil, nil, 0
	result, err := Bootstrap(context.Background(), f.cfg, f.image, contextPath)
	if err != nil || result["status"] != "bootstrapped" || result["initial_context"] != "installed" {
		t.Fatalf("retry refused: %v %v", result, err)
	}
}

func TestBootstrapKeepsARestoredSeedMarkerAndNamesALostContainer(t *testing.T) {
	f := newHostFixture(t)
	f.secret("SHIOAJI_API_KEY", "PRIVATE_API_KEY_VALUE")
	f.secret("SHIOAJI_SECRET_KEY", "PRIVATE_SECRET_KEY_VALUE")
	f.unit()
	// The Owner restored an earlier Paper workspace onto this host.
	marker := filepath.Join(f.cfg.Root, "paper", "workspace", ".seeded-from-image")
	if err := os.MkdirAll(filepath.Dir(marker), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(marker, nil, 0o644); err != nil {
		t.Fatal(err)
	}
	f.createFail = true
	_, err := Bootstrap(context.Background(), f.cfg, f.image, "")
	if err == nil || deploymentUnsafeError(err) || PublicError(err, nil).Code != "bootstrap_container_failed" {
		t.Fatalf("a lost first container is bootstrap's own failure: %v", err)
	}
	if _, err := os.Stat(marker); err != nil {
		t.Fatal("restored seed marker removed by a failed bootstrap")
	}
	if f.count("docker cp aiql-seed-paper:/opt/aiql/workspace/risk/.") != 0 {
		t.Fatal("restored state directories re-copied from the image")
	}
}
