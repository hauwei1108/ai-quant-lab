package papercontrol

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func validationHost(t *testing.T) *hostFixture {
	t.Helper()
	f := newHostFixture(t)
	f.copy("SHIOAJI_API_KEY", "PRIVATE_API_KEY_VALUE")
	f.copy("SHIOAJI_SECRET_KEY", "PRIVATE_SECRET_KEY_VALUE")
	return f
}

func TestValidateShioajiProvesTheCandidateReadOnlyAndRestoresThePriorBroker(t *testing.T) {
	f := validationHost(t)
	f.pointer("paper", f.image)
	f.brokerActive, f.listening = true, true
	validationDir := filepath.Join(f.cfg.Root, "paper/runtime/candidate-validation")
	agentContext := filepath.Join(f.cfg.Root, "paper/workspace/automation/agent-paper-candidate-validation-context.yaml")
	seen := []string{}
	f.probeHook = func(stage string) {
		seen = append(seen, stage)
		// The fixed Contexts are in place, read-only, before any probe runs.
		for name, want := range map[string]string{"broker-context.yaml": validationBrokerContext, "market-context.yaml": validationMarketContext} {
			raw, err := os.ReadFile(filepath.Join(validationDir, name))
			if err != nil || string(raw) != want {
				t.Fatalf("%s: %q %v", name, raw, err)
			}
		}
		if raw, err := os.ReadFile(agentContext); err != nil || string(raw) != validationAgentContext {
			t.Fatalf("agent context %q %v", raw, err)
		}
	}
	result, err := ValidateShioaji(context.Background(), f.cfg, f.other)
	if err != nil || result["status"] != "shioaji_validated" || result["image"] != f.other || result["shioaji_version"] != "1.7.7" || result["futures_accounts"] != int64(1) || result["contracts"] != 1 || result["simulation_instrument"] != "TMFR1" || result["transaction_authority"] != false {
		t.Fatalf("result=%v err=%v", result, err)
	}
	if strings.Join(seen, ",") != "broker,market,simulation" {
		t.Fatalf("probes %v", seen)
	}
	// Candidate installed for the probe, the prior release restored after it.
	if strings.Join(f.installs, ",") != f.other+","+f.image || f.stops != 0 {
		t.Fatalf("installs=%v stops=%d", f.installs, f.stops)
	}
	for _, path := range []string{validationDir, agentContext, filepath.Join(f.cfg.Root, "paper/workspace/data/market/realtime/cloud-release-shioaji-candidate-validation-contracts.json")} {
		if _, err := os.Lstat(path); !os.IsNotExist(err) {
			t.Fatal("validation artifact kept", path)
		}
	}
	broker := f.find("docker run --name aiql-shioaji-broker-validation ")
	for _, want := range []string{" --rm --pull never ", " --read-only ", " --cap-drop ALL ", " --security-opt no-new-privileges:true ", " --env AIQL_ENVIRONMENT=operational-validation ", " --mount type=bind,source=" + filepath.Dir(f.socket) + ",target=/run/aiql-broker,readonly ", " --mount type=bind,source=" + validationDir + ",target=/var/lib/aiql/candidate-validation ", " " + f.other + " quant-host-tool broker capabilities --context /var/lib/aiql/candidate-validation/broker-context.yaml --format json"} {
		if !strings.Contains(broker, want) {
			t.Fatalf("broker probe lacks %q: %s", want, broker)
		}
	}
	if simulation := f.find("docker run --name aiql-shioaji-simulation-validation "); !strings.HasSuffix(simulation, " "+f.other+" quant-host-tool broker simulation-instrument --context /opt/aiql/workspace/automation/agent-paper-candidate-validation-context.yaml --contract TMFR1 --format json") || strings.Contains(simulation, "candidate-validation,target") {
		t.Fatalf("simulation probe: %s", simulation)
	}
	for _, name := range []string{"broker", "market", "simulation"} {
		if f.count("docker rm -f aiql-shioaji-"+name+"-validation") != 1 {
			t.Fatalf("probe container %s not removed: %v", name, f.calls)
		}
	}
	for _, call := range f.calls {
		if strings.Contains(call, "PRIVATE_") {
			t.Fatal("secret value reached a command line", call)
		}
	}
	owned := 0
	for _, record := range f.chowns {
		if record.uid == runtimeImageUID && record.gid == runtimeImageUID && strings.HasPrefix(record.path, filepath.Join(f.cfg.Root, "paper")+"/") {
			owned++
		}
	}
	if owned < 4 {
		t.Fatalf("Runtime ownership missing: %v", f.chowns)
	}
}

func TestValidateShioajiOnAnEmptyHostStopsTheBrokerAfterTheProbeAndKeepsItForBootstrap(t *testing.T) {
	f := validationHost(t)
	if _, err := validateShioaji(context.Background(), f.cfg, f.image, true); err != nil || f.stops != 1 || strings.Join(f.installs, ",") != f.image {
		t.Fatalf("err=%v stops=%d installs=%v", err, f.stops, f.installs)
	}
	// The tmpfs copies come from the Owner's files; the probe never withdraws them.
	for _, name := range []string{"SHIOAJI_API_KEY", "SHIOAJI_SECRET_KEY"} {
		if _, err := os.Stat(filepath.Join(f.runtimeDir, name)); err != nil {
			t.Fatal("key copy withdrawn", name)
		}
	}
	f.stops, f.installs = 0, nil
	if _, err := validateShioaji(context.Background(), f.cfg, f.image, false); err != nil || f.stops != 0 || !f.brokerActive {
		t.Fatalf("bootstrap probe must leave the Broker serving: err=%v stops=%d active=%v", err, f.stops, f.brokerActive)
	}
}

func TestValidateShioajiFailsClosedOnEachProbeAndExposesOnlyTheStageAndCode(t *testing.T) {
	envelope := func(exit int, value recoveryObject) CommandResult {
		return CommandResult{ExitCode: exit, Stdout: append([]byte("Response Code: 0\n"), recoveryCanonical(value)...), Stderr: []byte("PRIVATE_STDERR")}
	}
	for _, tc := range []struct {
		name                          string
		mutate                        func(f *hostFixture)
		code, stage, vcode, exception string
		installs                      int
	}{
		{"keys_missing", func(f *hostFixture) { _ = os.Remove(filepath.Join(f.runtimeDir, "SHIOAJI_API_KEY")) }, "secrets_unavailable", "", "", "", 0},
		{"foreign_image", func(f *hostFixture) { f.images[f.other] = "dashboard" }, "paper_image_component_mismatch", "", "", "", 0},
		// The candidate install fails, the restore of the prior release is still attempted.
		{"broker_install_failed", func(f *hostFixture) { f.installFail = true }, "host_broker_install_failed", "", "", "", 2},
		{"order_permission_exposed", func(f *hostFixture) {
			f.probes["broker"] = envelope(0, recoveryObject{"schema_version": "1", "status": "ok", "data": recoveryObject{"shioaji_version": "1.7.7", "futures_account_count": 1, "fetch_contract": false, "subscribe_trade": false, "ca_activated": false, "order_permission_exposed": true}})
		}, "shioaji_validation_failed", "broker", "capabilities_invalid", "", 2},
		{"login_failed", func(f *hostFixture) {
			f.probes["broker"] = envelope(6, recoveryObject{"schema_version": "1", "status": "error", "error": recoveryObject{"code": "login_failed", "message": "PRIVATE_TOKEN_TRACE", "details": recoveryObject{"exception_type": "TokenError", "trace": "PRIVATE_TOKEN_TRACE"}}})
		}, "shioaji_validation_failed", "broker", "login_failed", "TokenError", 2},
		{"market_sdk_mismatch", func(f *hostFixture) {
			f.probes["market"] = envelope(0, recoveryObject{"schema_version": "1", "status": "ok", "data": recoveryObject{"sdk_version": "1.7.3", "read_only": true, "account_queries": false, "order_effect": "none", "contracts": []any{recoveryObject{"code": "TXF"}}}})
		}, "shioaji_validation_failed", "market", "contracts_invalid", "", 2},
		{"simulation_not_read_only", func(f *hostFixture) {
			f.probes["simulation"] = envelope(0, recoveryObject{"schema_version": "1", "status": "ok", "data": recoveryObject{"product": "TMF", "simulation": true, "production_accessed": false, "read_only": false, "instrument": recoveryObject{"reference": 23000}}})
		}, "shioaji_validation_failed", "simulation", "instrument_invalid", "", 2},
		{"simulation_without_reference", func(f *hostFixture) {
			f.probes["simulation"] = envelope(0, recoveryObject{"schema_version": "1", "status": "ok", "data": recoveryObject{"product": "TMF", "simulation": true, "production_accessed": false, "read_only": true, "instrument": recoveryObject{"reference": 0}}})
		}, "shioaji_validation_failed", "simulation", "instrument_invalid", "", 2},
		{"probe_without_envelope", func(f *hostFixture) { f.probes["market"] = CommandResult{Stdout: []byte("no envelope here\n")} }, "shioaji_validation_failed", "market", "invalid_output", "", 2},
		{"probe_exit_without_envelope", func(f *hostFixture) {
			f.probes["simulation"] = CommandResult{ExitCode: 1, Stdout: []byte("PRIVATE garbage")}
		}, "shioaji_validation_failed", "simulation", "invalid_output", "", 2},
		{"probe_unavailable", func(f *hostFixture) { f.probes["broker"] = CommandResult{ExitCode: 124} }, "shioaji_validation_failed", "broker", "invalid_output", "", 2},
	} {
		t.Run(tc.name, func(t *testing.T) {
			f := validationHost(t)
			f.pointer("paper", f.image)
			f.brokerActive, f.listening = true, true
			tc.mutate(f)
			_, err := ValidateShioaji(context.Background(), f.cfg, f.other)
			failure := PublicError(err, nil)
			if err == nil || failure.Code != tc.code {
				t.Fatalf("err=%v", err)
			}
			stage, _ := failure.Details["validation_stage"].(string)
			code, _ := failure.Details["validation_code"].(string)
			exception, _ := failure.Details["exception_type"].(string)
			if stage != tc.stage || code != tc.vcode || exception != tc.exception {
				t.Fatalf("details=%v", failure.Details)
			}
			if raw, _ := json.Marshal(failure.Details); strings.Contains(string(raw), "PRIVATE") {
				t.Fatal("private output escaped", string(raw))
			}
			// Whenever the candidate was installed for the probe, the prior Broker comes back.
			if len(f.installs) != tc.installs || tc.installs == 2 && f.installs[1] != f.image {
				t.Fatalf("installs=%v", f.installs)
			}
			if _, err := os.Lstat(filepath.Join(f.cfg.Root, "paper/runtime/candidate-validation")); !os.IsNotExist(err) {
				t.Fatal("validation directory kept")
			}
		})
	}
}

func TestShioajiValidationCommandRequiresAPausedIdlePaperHost(t *testing.T) {
	f := validationHost(t)
	f.pointer("paper", f.image)
	// A bootstrapped host: the Paper container runs and the Live skeleton is
	// created, never started.
	f.containers["aiql-operational"], f.containers["aiql-live"] = "running", "created"
	f.brokerActive, f.listening = true, true
	c, err := NewController(f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	f.timersActive = true
	if _, err := c.Execute(context.Background(), []string{"validate-shioaji", f.other}); err == nil || PublicError(err, nil).Code != "portfolio_timers_not_paused" || f.count("docker run") != 0 || len(f.installs) != 0 {
		t.Fatalf("probe ran next to active trading: %v %v", err, f.calls)
	}
	f.timersActive = false
	lock := filepath.Join(f.cfg.StateDir, "portfolio-runtime.lock")
	held := true
	f.probeHook = func(string) { held = held && f.locks.held[lock] > 0 }
	value, err := c.Execute(context.Background(), []string{"validate-shioaji", f.other})
	if err != nil || value.(map[string]any)["status"] != "shioaji_validated" || !held || f.locks.held[lock] != 0 || strings.Join(f.installs, ",") != f.other+","+f.image {
		t.Fatalf("value=%v err=%v held=%v installs=%v", value, err, held, f.installs)
	}
	// An empty host has nothing to pause: no unit state is consulted.
	if err := os.Remove(filepath.Join(f.cfg.Root, "deployments", "paper.current")); err != nil {
		t.Fatal(err)
	}
	f.calls, f.installs = nil, nil
	if value, err := c.Execute(context.Background(), []string{"validate-shioaji", f.image}); err != nil || value.(map[string]any)["status"] != "shioaji_validated" || f.count("systemctl show") != 0 {
		t.Fatalf("value=%v err=%v calls=%v", value, err, f.calls)
	}
	if _, err := c.Execute(context.Background(), []string{"validate-shioaji", "latest"}); err == nil || PublicError(err, nil).Code != "paper_image_invalid" {
		t.Fatalf("tag accepted: %v", err)
	}
}

func TestPublicDetailsCarryOnlyTheSecretStatesAndTheValidationStage(t *testing.T) {
	failure := PublicError(&Failure{Code: "secrets_unavailable", Details: map[string]any{"secrets": map[string]any{"SHIOAJI_API_KEY": "invalid", "FINMIND_TOKEN": "present", "SHIOAJI_SECRET_KEY": "PRIVATE_VALUE", "EXTRA": "present"}}}, nil)
	if secrets, _ := failure.Details["secrets"].(map[string]any); len(secrets) != 2 || secrets["SHIOAJI_API_KEY"] != "invalid" || secrets["FINMIND_TOKEN"] != "present" {
		t.Fatalf("details=%v", failure.Details)
	}
	failure = PublicError(validationFailure("market", "Contracts-Invalid", "Some Exception"), nil)
	if failure.Code != "shioaji_validation_failed" || failure.Details["validation_stage"] != "market" || failure.Details["validation_code"] != "invalid_output" || failure.Details["exception_type"] != nil {
		t.Fatalf("details=%v", failure.Details)
	}
	failure = PublicError(&Failure{Code: "shioaji_validation_failed", Details: map[string]any{"validation_stage": "secret stage", "validation_code": "login_failed"}}, nil)
	if failure.Details["validation_stage"] != nil || failure.Details["validation_code"] != nil {
		t.Fatalf("unregistered stage leaked: %v", failure.Details)
	}
}

func TestValidateShioajiCleansUpAndRestoresEvenWhenTheRequestWasCancelled(t *testing.T) {
	f := validationHost(t)
	f.pointer("paper", f.image)
	f.brokerActive, f.listening = true, true
	base := f.cfg.Runner
	f.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
		// exec.CommandContext refuses to start a process on a done context.
		if ctx.Err() != nil {
			return CommandResult{}, ctx.Err()
		}
		return base.Run(ctx, c)
	})
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	f.probeHook = func(stage string) {
		if stage == "market" {
			cancel()
		}
	}
	_, err := ValidateShioaji(ctx, f.cfg, f.other)
	if err == nil || PublicError(err, nil).Code != "shioaji_validation_failed" {
		t.Fatalf("err=%v", err)
	}
	// Ctrl-C or SIGTERM during a probe still removes the probe containers and
	// puts the prior release back in service.
	if f.count("docker rm -f aiql-shioaji-") != 3 || strings.Join(f.installs, ",") != f.other+","+f.image {
		t.Fatalf("cleanup skipped on cancellation: calls=%v installs=%v", f.calls, f.installs)
	}
	if _, err := os.Lstat(filepath.Join(f.cfg.Root, "paper/runtime/candidate-validation")); !os.IsNotExist(err) {
		t.Fatal("validation directory kept")
	}
}

func TestValidateShioajiFailsWhenAnotherReleaseServedTheProbes(t *testing.T) {
	f := validationHost(t)
	f.pointer("paper", f.image)
	f.brokerActive, f.listening = true, true
	f.probeHook = func(stage string) {
		if stage == "simulation" {
			// The safety path reinstalled the current release under the probes.
			current := filepath.Join(f.brokerDir, "current")
			_ = os.Remove(current)
			if err := os.Symlink(filepath.Join(f.brokerDir, "releases", strings.TrimPrefix(f.image, "sha256:")), current); err != nil {
				t.Fatal(err)
			}
		}
	}
	_, err := ValidateShioaji(context.Background(), f.cfg, f.other)
	failure := PublicError(err, nil)
	if err == nil || failure.Code != "shioaji_validation_failed" || failure.Details["validation_stage"] != "broker" || failure.Details["validation_code"] != "gateway_changed" {
		t.Fatalf("err=%v details=%v", err, failure.Details)
	}
	if strings.Join(f.installs, ",") != f.other+","+f.image {
		t.Fatalf("installs=%v", f.installs)
	}
}

func TestValidateShioajiReportsABrokerThatNeitherRestoredNorStopped(t *testing.T) {
	f := validationHost(t)
	f.pointer("paper", f.image)
	f.brokerActive, f.listening = true, true
	healthyBroker := f.probes["broker"]
	baseInstall := hostBrokerInstall
	hostBrokerInstall = func(ctx context.Context, cfg Config, image string) (map[string]any, error) {
		if image == f.image {
			return nil, fail("host_broker_install_failed")
		}
		return baseInstall(ctx, cfg, image)
	}
	t.Cleanup(func() { hostBrokerInstall = baseInstall })
	f.stopFails = true
	// A failed probe whose restore and stop both fail names the restore, and
	// still carries the probe's stage and code.
	f.probes["broker"] = CommandResult{ExitCode: 6, Stdout: recoveryCanonical(recoveryObject{"schema_version": "1", "status": "error", "error": recoveryObject{"code": "login_failed", "message": "PRIVATE"}})}
	_, err := ValidateShioaji(context.Background(), f.cfg, f.other)
	failure := PublicError(err, nil)
	if err == nil || failure.Code != "shioaji_validation_restore_failed" || failure.Details["validation_stage"] != "broker" || failure.Details["validation_code"] != "login_failed" {
		t.Fatalf("err=%v details=%v", err, failure.Details)
	}
	// A successful probe with a failed restore is a failure too: the result
	// would otherwise say the candidate is usable while the gateway is unknown.
	f.probes["broker"] = healthyBroker
	result, err := ValidateShioaji(context.Background(), f.cfg, f.other)
	if err == nil || result != nil || PublicError(err, nil).Code != "shioaji_validation_restore_failed" {
		t.Fatalf("result=%v err=%v", result, err)
	}
	// When the stop works, the probe's own failure is what comes back.
	f.stopFails = false
	f.probes["broker"] = CommandResult{ExitCode: 6, Stdout: recoveryCanonical(recoveryObject{"schema_version": "1", "status": "error", "error": recoveryObject{"code": "login_failed", "message": "PRIVATE"}})}
	if _, err := ValidateShioaji(context.Background(), f.cfg, f.other); err == nil || PublicError(err, nil).Code != "shioaji_validation_failed" {
		t.Fatalf("err=%v", err)
	}
}
