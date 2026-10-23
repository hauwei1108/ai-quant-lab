package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// modelHost is a capability host with a daily Context, a frozen market root,
// a worker's private output directory and the Owner's key file.
func modelHost(t *testing.T) (*hostFixture, *Controller, []string) {
	t.Helper()
	f, c := capabilityHost(t)
	f.marketDir(marketRootTMF)
	f.secret("OPENAI_API_KEY", "PRIVATE_OPENAI_KEY_VALUE\n")
	private := filepath.Join(f.paper(), "workspace", "automation", "agent-paper-inbox", "2026-10-23", "workers", "premarket-"+strings.Repeat("a", 32))
	if err := os.MkdirAll(private, 0o700); err != nil {
		t.Fatal(err)
	}
	input := filepath.Join(f.paper(), "workspace", "automation", "agent-paper-inbox", "2026-10-23", "premarket.input.json")
	if err := os.WriteFile(input, []byte(`{"schema_version":3}`), 0o440); err != nil {
		t.Fatal(err)
	}
	premarket := filepath.Join(f.paper(), "workspace", "automation", "agent-paper-inbox", "2026-10-23", "premarket.json")
	if err := os.WriteFile(premarket, []byte(`{"action":"cash"}`), 0o440); err != nil {
		t.Fatal(err)
	}
	f.exec = func(cmd Command) (CommandResult, bool) {
		if strings.Contains(execText(cmd), " paper-day market-roots ") {
			return recoveryTestObject(recoveryObject{"market_roots": []any{marketRootTMF, marketRootTXInstitute}, "available_market_roots": []any{marketRootTMF}, "daily_selection": true}), true
		}
		return CommandResult{}, false
	}
	context := filepath.Join(f.paper(), "runtime", deploymentContexts[0])
	return f, c, []string{"premarket", "codex", input, filepath.Join(private, "codex-1"), premarket, context}
}

// decisionFake answers the decision container run by writing the proposal the
// worker would write; it fails when asked to.
func decisionFake(f *hostFixture, exit int) *string {
	seen := ""
	f.runs = func(cmd Command) (CommandResult, bool) {
		text := execText(cmd)
		if !strings.Contains(text, " --label aiql.paper.component=decision ") {
			return CommandResult{}, false
		}
		seen = text
		if exit != 0 {
			return CommandResult{ExitCode: exit, Stdout: []byte("PRIVATE_MODEL_STDOUT"), Stderr: []byte("PRIVATE_MODEL_STDERR")}, true
		}
		for i, arg := range cmd.Args {
			if arg == "--mount" && strings.HasSuffix(cmd.Args[i+1], ",dst="+modelOutputMount) {
				source := strings.TrimPrefix(strings.SplitN(cmd.Args[i+1], ",", 2)[1], "src=")
				source = strings.TrimSuffix(source, ",dst="+modelOutputMount)
				if err := os.WriteFile(filepath.Join(source, "paper-decision.json"), []byte(`{"action":"cash"}`), 0o600); err != nil {
					f.t.Fatal(err)
				}
			}
		}
		return CommandResult{Stdout: []byte("PRIVATE_MODEL_STDOUT")}, true
	}
	return &seen
}

func TestRunModelStartsTheProxyWithTheKeyOnStdinAndTheWorkerBehindIt(t *testing.T) {
	f, c, args := modelHost(t)
	seen := decisionFake(f, 0)
	result, err := c.runModelCapability(context.Background(), 8*time.Minute, args...)
	if err != nil || result.ExitCode != 0 || len(result.Stdout) != 0 || len(result.Stderr) != 0 {
		t.Fatalf("result=%v err=%v", result, err)
	}
	operation := modelOperationID(strings.Repeat("a", 32), args)
	proxy := "aiql-paper-proxy-" + operation
	if len(f.started) != 1 {
		t.Fatalf("started=%v", f.started)
	}
	start := f.started[0]
	if string(start.Input) != "PRIVATE_OPENAI_KEY_VALUE\n" || len(start.ExtraFiles) != 0 || start.Timeout != 9*time.Minute {
		t.Fatalf("proxy start: input bytes=%d files=%d timeout=%s", len(start.Input), len(start.ExtraFiles), start.Timeout)
	}
	startText := strings.Join(start.Args, " ")
	for _, want := range []string{"run --rm --pull never --interactive --name " + proxy + " ", " --label aiql.paper.operation=" + operation + " ", " --label aiql.paper.invocation=" + strings.Repeat("a", 32) + " ", " --label aiql.paper.component=proxy ", " --user 10001:10001 ", " --cap-drop ALL ", " --security-opt no-new-privileges:true ", " --read-only ", " --network bridge ", " --log-driver journald --log-opt tag=aiql-paper-openai-proxy-premarket " + f.image + " codex-responses-api-proxy --port 8080"} {
		if !strings.Contains(startText, want) {
			t.Fatalf("proxy lacks %q: %s", want, startText)
		}
	}
	if strings.Contains(startText, "OPENAI") || strings.Contains(startText, "PRIVATE") {
		t.Fatal("key reached the proxy command line")
	}
	// The worker joins the proxy's network namespace, has no Broker socket and
	// no SQLite, mounts the input, the output, the configuration, the frozen
	// root and the daily roster-less context read-only.
	decision := *seen
	for _, want := range []string{"docker run --rm --pull never --name aiql-paper-decision-" + operation + " ", " --label aiql.paper.component=decision ", " --user 10001:10001 --cap-drop ALL --security-opt no-new-privileges:true --pids-limit 256 ", " --env AIQL_IMAGE_DIGEST=" + f.image + " ", " --mount type=bind,src=" + args[2] + ",dst=/opt/aiql/.paper-inputs/input.json,readonly ", " --mount type=bind,src=" + args[3] + ",dst=/opt/aiql/.codex-output ", " --tmpfs /home/aiql:rw,noexec,nosuid,nodev,uid=10001,gid=10001,mode=0700,size=32m ", " --log-driver journald --log-opt tag=aiql-paper-decision-premarket ", " --mount type=bind,src=" + filepath.Join(f.paper(), filepath.FromSlash(marketRootTMF)) + ",dst=/opt/aiql/" + marketRootTMF + ",readonly ", " --tmpfs /opt/aiql/" + marketRootTXInstitute + ":ro,noexec,nosuid,nodev,size=1m ", " --mount type=bind,src=" + args[5] + ",dst=/opt/aiql/.paper-inputs/trial-context.json,readonly ", " --network container:" + proxy + " --env CODEX_PROXY_PORT=8080 " + f.image + " quant-cloud-runtime paper-day propose --repository-root /opt/aiql --input-snapshot /opt/aiql/.paper-inputs/input.json --output /opt/aiql/.codex-output/paper-decision.json --phase premarket --proposal-mode codex --task-context /opt/aiql/.paper-inputs/trial-context.json"} {
		if !strings.Contains(decision, want) {
			t.Fatalf("decision lacks %q:\n%s", want, decision)
		}
	}
	for _, forbidden := range []string{"/run/aiql-broker", "runtime.sqlite3", "OPENAI", "PRIVATE", "--network none", "premarket.json"} {
		if strings.Contains(decision, forbidden) {
			t.Fatalf("decision carries %q", forbidden)
		}
	}
	if !strings.Contains(decision, " --mount type=bind,source="+filepath.Join(f.paper(), filepath.FromSlash(fixtureRosterPath))+",target=/opt/aiql/"+fixtureRosterPath+",readonly ") {
		t.Fatalf("roster not mounted read-only: %s", decision)
	}
	if !(f.index("START docker run --rm --pull never --interactive --name "+proxy) < f.index("docker inspect --format {{.State.Running}} "+proxy) && f.index("docker inspect --format {{.State.Running}} "+proxy) < f.index("docker run --rm --pull never --name aiql-paper-decision-")) {
		t.Fatalf("order: %v", f.calls)
	}
	// The worker stops its own proxy on return; the owner then inspects both
	// of its containers by name and finds nothing left to remove by ID.
	if f.count("docker rm -f "+proxy) != 1 || len(f.removedIDs) != 0 || len(f.containers) != 2 || f.count("docker inspect --type container --format "+modelContainerProjection+" "+proxy) != 1 || f.count("docker inspect --type container --format "+modelContainerProjection+" aiql-paper-decision-"+operation) != 1 {
		t.Fatalf("cleanup: rm=%d removed=%v containers=%v calls=%v", f.count("docker rm -f "+proxy), f.removedIDs, f.containers, f.calls)
	}
	if _, err := os.Stat(filepath.Join(args[3], "paper-decision.json")); err != nil {
		t.Fatal("proposal missing", err)
	}
	f.assertNoPrivateOutput()
	// A drifted roster stops the worker before any container.
	if err := os.WriteFile(filepath.Join(f.paper(), filepath.FromSlash(fixtureRosterPath)), []byte("changed"), 0o644); err != nil {
		t.Fatal(err)
	}
	f.calls, f.started = nil, nil
	if _, err := c.runModelCapability(context.Background(), 8*time.Minute, args...); err == nil || PublicError(err, nil).Code != "paper_roster_drifted" || f.count("docker run --rm --pull never --name aiql-paper-decision-") != 0 || len(f.started) != 0 {
		t.Fatalf("drifted roster: %v calls=%v", err, f.calls)
	}
}

func TestRunModelFallbackHasNoNetworkAndNeedsNoKey(t *testing.T) {
	f, c, args := modelHost(t)
	if err := os.Remove(filepath.Join(f.secretsDir, "OPENAI_API_KEY")); err != nil {
		t.Fatal(err)
	}
	args[1] = "fallback"
	args = append(args, "chooser_unavailable")
	seen := decisionFake(f, 0)
	if _, err := c.runModelCapability(context.Background(), 8*time.Minute, args...); err != nil {
		t.Fatal(err)
	}
	if len(f.started) != 0 || !strings.Contains(*seen, " --network none "+f.image+" quant-cloud-runtime paper-day propose ") || !strings.HasSuffix(*seen, " --proposal-mode fallback --task-context /opt/aiql/.paper-inputs/trial-context.json --fallback-reason chooser_unavailable") {
		t.Fatalf("started=%v decision=%s", f.started, *seen)
	}
	// Intraday binds the premarket decision read-only.
	args[0], args[1] = "intraday", "fallback"
	args = args[:7]
	if _, err := c.runModelCapability(context.Background(), 8*time.Minute, args...); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(*seen, " --mount type=bind,src="+args[4]+",dst=/opt/aiql/.paper-inputs/premarket.json,readonly ") || !strings.Contains(*seen, " --phase intraday --proposal-mode fallback --decision /opt/aiql/.paper-inputs/premarket.json --task-context ") {
		t.Fatalf("intraday decision: %s", *seen)
	}
}

func TestRunModelHidesAStaleDirectoryOfAnUnavailableRootFromTheWorker(t *testing.T) {
	f, c, args := modelHost(t)
	f.marketDir(marketRootTXInstitute) // on disk, but not available for this input
	seen := decisionFake(f, 0)
	if _, err := c.runModelCapability(context.Background(), 8*time.Minute, args...); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(*seen, " --tmpfs /opt/aiql/"+marketRootTXInstitute+":ro,noexec,nosuid,nodev,size=1m ") || strings.Contains(*seen, "src="+filepath.Join(f.paper(), filepath.FromSlash(marketRootTXInstitute))) {
		t.Fatalf("stale root reached the worker: %s", *seen)
	}
}

func TestRunModelFailsClosedOnAMissingKeyAForeignRootOrAStoppedProxy(t *testing.T) {
	f, c, args := modelHost(t)
	decisionFake(f, 0)
	// No usable key: the model mode is unavailable and nothing starts.
	for _, content := range []string{"", "two words\n", strings.Repeat("x", 5000)} {
		if err := os.WriteFile(filepath.Join(f.secretsDir, "OPENAI_API_KEY"), []byte(content), 0o400); err != nil {
			t.Fatal(err)
		}
		if _, err := c.runModelCapability(context.Background(), 8*time.Minute, args...); err == nil || len(f.started) != 0 {
			t.Fatalf("key of %d bytes accepted: %v", len(content), err)
		}
	}
	if err := os.Remove(filepath.Join(f.secretsDir, "OPENAI_API_KEY")); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink("/etc/hostname", filepath.Join(f.secretsDir, "OPENAI_API_KEY")); err != nil {
		t.Fatal(err)
	}
	if _, err := c.runModelCapability(context.Background(), 8*time.Minute, args...); err == nil || PublicError(err, nil).Code != "model_key_unavailable" || len(f.started) != 0 {
		t.Fatalf("linked key accepted: %v", err)
	}
	_ = os.Remove(filepath.Join(f.secretsDir, "OPENAI_API_KEY"))
	f.secret("OPENAI_API_KEY", "PRIVATE_OPENAI_KEY_VALUE")
	// A proxy that never reports running stops the attempt before any worker.
	f.startFail = true
	if _, err := c.runModelCapability(context.Background(), 8*time.Minute, args...); err == nil || f.count("docker run --rm --pull never --name aiql-paper-decision-") != 0 {
		t.Fatalf("worker ran without a proxy: %v calls=%v", err, f.calls)
	}
	f.startFail = false
	// A legacy Context cannot start a worker on an incomplete picture: the
	// unavailable root is a refusal, never an empty directory.
	f.writeContext(recoveryObject{"context_schema_version": 3, "operational_release_id": "fixture-release"})
	f.exec = func(cmd Command) (CommandResult, bool) { return CommandResult{}, false }
	result, err := c.runModelCapability(context.Background(), 8*time.Minute, args...)
	if err == nil || PublicError(err, nil).Code != "paper_decision_market_mount_invalid" || result.ExitCode != 1 || f.count("docker run --rm --pull never --name aiql-paper-decision-") != 0 {
		t.Fatalf("legacy worker started with a missing root: %v", err)
	}
	// A failed worker returns no output and leaves no container.
	f, c, args = modelHost(t)
	decisionFake(f, 1)
	result, err = c.runModelCapability(context.Background(), 8*time.Minute, args...)
	if err == nil || PublicError(err, nil).Code != "model_process_failed" || len(result.Stdout) != 0 || len(result.Stderr) != 0 || len(f.containers) != 2 {
		t.Fatalf("result=%v err=%v containers=%v", result, err, f.containers)
	}
	f.assertNoPrivateOutput()
}
