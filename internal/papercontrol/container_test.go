package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func containerHost(t *testing.T) (*hostFixture, *Deployment) {
	t.Helper()
	f := newHostFixture(t)
	f.copy("SHIOAJI_API_KEY", "PRIVATE_API_KEY_VALUE")
	f.copy("SHIOAJI_SECRET_KEY", "PRIVATE_SECRET_KEY_VALUE")
	f.copy("FINMIND_TOKEN", "PRIVATE_FINMIND_VALUE")
	d, err := NewDeployment(f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	return f, d
}

func TestCreateContainerBuildsThePaperContainerFromTheExactImageWithJournaldAndTheHostMounts(t *testing.T) {
	f, d := containerHost(t)
	if err := d.createContainer(context.Background(), "paper", f.image, false); err != nil {
		t.Fatal(err)
	}
	base := filepath.Join(f.cfg.Root, "paper")
	want := "docker create --pull never --name aiql-operational --restart unless-stopped --memory 768m --cpus 1.5 --security-opt no-new-privileges:true --cap-drop ALL --log-driver journald --log-opt tag=aiql-paper --env AIQL_ENVIRONMENT=operational --env AIQL_INITIALIZE_DB=true --env AIQL_IMAGE_DIGEST=" + f.image + " --env AIQL_TRANSACTION_AUTHORITY=false --env AIQL_LIVE_EFFECT=none --mount type=bind,source=" + base + "/runtime,target=/var/lib/aiql"
	for _, dir := range []string{"data", "risk", "execution", "broker", "automation", "qa"} {
		want += " --mount type=bind,source=" + base + "/workspace/" + dir + ",target=/opt/aiql/workspace/" + dir
	}
	want += " --mount type=bind,source=" + base + "/exports,target=/opt/aiql/workspace/exports"
	want += " --mount type=bind,source=" + f.runtimeDir + "/FINMIND_TOKEN,target=/run/secrets/FINMIND_TOKEN,readonly"
	want += " --mount type=bind,source=" + filepath.Dir(f.socket) + ",target=/run/aiql-broker,readonly"
	want += " --mount type=bind,source=" + base + "/read-api,target=/run/aiql-read-api --env AIQL_READ_API_SOCKET=/run/aiql-read-api/dashboard.sock"
	want += " --mount type=bind,source=" + filepath.Join(f.cfg.Root, "paper-selector") + ",target=/opt/aiql/.paper-selector,readonly"
	want += " " + f.image
	if create := f.find("docker create --pull never --name aiql-operational "); create != want {
		t.Fatalf("create:\n%s\nwant:\n%s", create, want)
	}
	if !(f.index("docker image inspect "+f.image) < f.index("docker create --pull never --name aiql-seed-paper ") && f.index("docker stop -t 20 aiql-operational") < f.index("docker rm -f aiql-operational") && f.index("docker rm -f aiql-operational") < f.index("docker create --pull never --name aiql-operational ") && f.index("docker create --pull never --name aiql-operational ") < f.index("docker start aiql-operational")) {
		t.Fatalf("order: %v", f.calls)
	}
	if raw, err := os.ReadFile(filepath.Join(f.cfg.Root, "deployments", "paper.current")); err != nil || string(raw) != f.image+"\n" {
		t.Fatalf("pointer %q %v", raw, err)
	}
	if _, err := os.Lstat(filepath.Join(f.cfg.Root, "deployments", "paper.previous")); !os.IsNotExist(err) {
		t.Fatal("first install wrote a previous pointer")
	}
	if _, err := os.Stat(filepath.Join(f.cfg.Root, "deployments", "paper.host-broker-required")); err != nil {
		t.Fatal(err)
	}
	if strings.Join(f.installs, ",") != f.image {
		t.Fatalf("installs=%v", f.installs)
	}
	// The Repository selector is published once, read-only for the Runtime user.
	current := filepath.Join(f.cfg.Root, "paper-selector", "current.json")
	if info, err := os.Stat(current); err != nil || info.Mode().Perm() != 0o440 {
		t.Fatalf("selector %v %v", info, err)
	}
	if raw, _ := os.ReadFile(current); !strings.Contains(string(raw), `"version":"2.0.0"`) {
		t.Fatalf("selector content %q", raw)
	}
	if _, err := os.Stat(filepath.Join(base, "workspace", ".seeded-from-image")); err != nil || f.count("chown -R 10001:10001 "+base+"/workspace") != 1 {
		t.Fatalf("workspace seed: %v %v", err, f.calls)
	}
	for _, call := range f.calls {
		if strings.Contains(call, "docker pull") || strings.Contains(call, "awslogs") || strings.Contains(call, "PRIVATE_") {
			t.Fatal("forbidden command content", call)
		}
	}
}

func TestCreateContainerKeepsLiveAsANeverStartedSkeletonWithoutSecrets(t *testing.T) {
	f, d := containerHost(t)
	if err := d.createContainer(context.Background(), "live", f.image, false); err != nil {
		t.Fatal(err)
	}
	create := f.find("docker create --pull never --name aiql-live ")
	for _, want := range []string{" --restart no --memory 512m ", " --log-driver journald --log-opt tag=aiql-live ", " --env AIQL_ENVIRONMENT=live ", " --env AIQL_LIVE_EFFECT=none "} {
		if !strings.Contains(create, want) {
			t.Fatalf("live create lacks %q: %s", want, create)
		}
	}
	for _, forbidden := range []string{"FINMIND_TOKEN", "/run/aiql-broker", ".paper-selector"} {
		if strings.Contains(create, forbidden) {
			t.Fatalf("live skeleton carries %q: %s", forbidden, create)
		}
	}
	if f.count("docker start") != 0 || len(f.installs) != 0 {
		t.Fatalf("live skeleton started or Broker touched: %v %v", f.calls, f.installs)
	}
	if raw, _ := os.ReadFile(filepath.Join(f.cfg.Root, "deployments", "live.current")); string(raw) != f.image+"\n" {
		t.Fatalf("live pointer %q", raw)
	}
	f.calls = nil
	if err := d.createContainer(context.Background(), "development", f.image, false); err != nil {
		t.Fatal(err)
	}
	if create := f.find("docker create --pull never --name aiql-development "); !strings.Contains(create, " --restart no --memory 1200m ") || !strings.Contains(create, " --env AIQL_ENVIRONMENT=development ") || !strings.Contains(create, "FINMIND_TOKEN") || f.count("docker start") != 0 {
		t.Fatalf("development create: %s", create)
	}
	if err := d.createContainer(context.Background(), "shadow", f.image, false); err == nil || PublicError(err, nil).Code != "paper_environment_invalid" {
		t.Fatalf("unknown environment accepted: %v", err)
	}
	if err := d.createContainer(context.Background(), "paper", "latest", false); err == nil || PublicError(err, nil).Code != "paper_image_invalid" {
		t.Fatalf("tag accepted: %v", err)
	}
}

func TestCreateContainerNeverReinitializesAPaperThatHasAPointerButNoDatabase(t *testing.T) {
	f, d := containerHost(t)
	f.pointer("paper", f.image)
	if err := d.createContainer(context.Background(), "paper", f.other, false); err == nil || PublicError(err, nil).Code != "paper_canonical_sqlite_missing" || f.count("docker create --pull never --name aiql-operational") != 0 {
		t.Fatalf("missing database accepted: %v %v", err, f.calls)
	}
	database := filepath.Join(f.cfg.Root, "paper", "runtime", "runtime.sqlite3")
	if err := os.MkdirAll(filepath.Dir(database), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(database, []byte("sqlite"), 0o600); err != nil {
		t.Fatal(err)
	}
	f.calls = nil
	if err := d.createContainer(context.Background(), "paper", f.other, false); err != nil {
		t.Fatal(err)
	}
	if create := f.find("docker create --pull never --name aiql-operational "); !strings.Contains(create, " --env AIQL_INITIALIZE_DB=false ") || !strings.HasSuffix(create, " "+f.other) {
		t.Fatalf("create: %s", create)
	}
	previous, _ := os.ReadFile(filepath.Join(f.cfg.Root, "deployments", "paper.previous"))
	current, _ := os.ReadFile(filepath.Join(f.cfg.Root, "deployments", "paper.current"))
	if string(previous) != f.image+"\n" || string(current) != f.other+"\n" {
		t.Fatalf("pointers previous=%q current=%q", previous, current)
	}
}

func TestCreateContainerConfigurationOnlyReusesTheRunningImageAndTheSavedFinMindState(t *testing.T) {
	f, d := containerHost(t)
	f.pointer("paper", f.image)
	f.brokerActive, f.listening = true, true
	database := filepath.Join(f.cfg.Root, "paper", "runtime", "runtime.sqlite3")
	if err := os.MkdirAll(filepath.Dir(database), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(database, []byte("sqlite"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := d.createContainer(context.Background(), "paper", f.image, true); err == nil || PublicError(err, nil).Code != "paper_configuration_apply_failed" {
		t.Fatalf("missing switch snapshot accepted: %v", err)
	}
	if err := os.MkdirAll(f.cfg.StateDir, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(f.cfg.StateDir, "paper-switch.pending.json"), []byte(`{"finmind_mounted":true}`), 0o600); err != nil {
		t.Fatal(err)
	}
	f.calls = nil
	if err := d.createContainer(context.Background(), "paper", f.image, true); err != nil {
		t.Fatal(err)
	}
	if create := f.find("docker create --pull never --name aiql-operational "); !strings.Contains(create, "FINMIND_TOKEN,target=/run/secrets/FINMIND_TOKEN,readonly") || f.count("docker create --pull never --name aiql-seed-paper") != 0 || f.count("docker image inspect") != 0 || len(f.installs) != 0 || f.count("docker start aiql-operational") != 1 {
		t.Fatalf("configuration apply: %s %v %v", create, f.calls, f.installs)
	}
	if err := d.createContainer(context.Background(), "paper", f.other, true); err == nil || PublicError(err, nil).Code != "paper_configuration_apply_failed" {
		t.Fatalf("configuration apply changed the image: %v", err)
	}
	f.brokerActive = false
	if err := d.createContainer(context.Background(), "paper", f.image, true); err == nil || PublicError(err, nil).Code != "paper_configuration_apply_failed" {
		t.Fatalf("configuration apply without a serving Broker: %v", err)
	}
}

func TestWaitHealthyWaitsForARunningHealthyPaperAndAListeningBroker(t *testing.T) {
	f, d := containerHost(t)
	f.brokerActive, f.listening = true, true
	f.health = []string{"created none", "running starting", "running healthy"}
	if err := d.waitHealthy(context.Background(), "paper"); err != nil || f.count("docker inspect --format {{.State.Status}} {{if .State.Health}}") != 3 {
		t.Fatalf("err=%v inspects=%d", err, f.count("docker inspect"))
	}
	f.listening = false
	if err := d.waitHealthy(context.Background(), "paper"); err == nil || PublicError(err, nil).Code != "paper_container_unhealthy" {
		t.Fatalf("healthy container without a listening Broker accepted: %v", err)
	}
	f.listening = true
	for i := 0; i < 30; i++ {
		f.health = append(f.health, "running unhealthy")
	}
	if err := d.waitHealthy(context.Background(), "paper"); err == nil || PublicError(err, nil).Code != "paper_container_unhealthy" {
		t.Fatalf("unhealthy container accepted: %v", err)
	}
	f.health = nil
	if err := d.waitHealthy(context.Background(), "live"); err != nil {
		t.Fatal(err)
	}
}
