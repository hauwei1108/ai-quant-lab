package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// batchHost prepares a paused healthy Paper whose Broker serves the pointer's
// release, with the fakes of a full validation batch.
func batchHost(t *testing.T) (*rehearsalFake, *Controller, string) {
	t.Helper()
	r, c := newRehearsalFake(t)
	r.acceptanceWritesPremarket = true
	f := r.f
	f.marketDir(marketRootTXInstitute)
	expected := strings.TrimPrefix(f.image, "sha256:")
	release := filepath.Join(f.brokerDir, "releases", expected)
	if err := os.MkdirAll(release, 0o755); err != nil {
		t.Fatal(err)
	}
	_ = os.Remove(filepath.Join(f.brokerDir, "current"))
	if err := os.Symlink(release, filepath.Join(f.brokerDir, "current")); err != nil {
		t.Fatal(err)
	}
	previousRuns := f.runs
	f.runs = func(cmd Command) (CommandResult, bool) {
		if strings.Contains(execText(cmd), " --entrypoint /opt/venv/bin/python ") {
			r.trace = append(r.trace, execText(cmd))
			if r.failure == "native" {
				return CommandResult{ExitCode: 1, Stdout: []byte("PRIVATE_NATIVE_TRACE")}, true
			}
			return recoveryTestObject(recoveryObject{"status": "passed", "scope": "isolated_native_lifecycle", "external_orders_submitted": false, "paper_changed": false, "live_effect": "none"}), true
		}
		return previousRuns(cmd)
	}
	previousExec := f.exec
	f.exec = func(cmd Command) (CommandResult, bool) {
		text := execText(cmd)
		if strings.Contains(text, "simulation-snapshot") {
			r.trace = append(r.trace, text)
			output := decisionArg(cmd.Args, "--output")
			snapshot := recoveryObject{"schema_version": 1, "source_tool": "broker", "verified": true, "environment": "simulation", "simulation": true, "production_accessed": false, "test_fixture": false, "identifiers_redacted": true, "as_of": f.now.Format(time.RFC3339Nano), "current_total_contracts": 0, "position_count": 0, "positions": []any{}, "orders_verified": true, "order_count": 0, "active_order_count": 0, "unknown_order_count": 0}
			raw := recoveryCanonical(snapshot)
			if err := os.WriteFile(f.hostPath(output), raw, 0o600); err != nil {
				f.t.Fatal(err)
			}
			data := recoveryObject{"artifact": output, "sha256": recoveryHash(raw)}
			for key, value := range snapshot {
				data[key] = value
			}
			return recoveryTestObject(recoveryObject{"schema_version": "1", "tool": "broker", "command": "simulation-snapshot", "status": "ok", "data": data}), true
		}
		return previousExec(cmd)
	}
	return r, c, expected
}

func TestValidationBatchRunsEveryGroupAndRemovesItsOwnQADirectory(t *testing.T) {
	r, c, expected := batchHost(t)
	r.f.cwd = filepath.Join(r.f.brokerDir, "releases", expected)
	value, err := c.portfolioValidationBatch(context.Background(), expected)
	if err != nil || value["status"] != "passed" || !validRehearsalResult("rehearse-batch", value) {
		t.Fatalf("value=%v err=%v", recoveryCanonical(value), err)
	}
	groups := recoveryMap(value["groups"])
	if recoveryMap(groups["premarket_input"])["model_service"] != "observed" || recoveryMap(groups["intraday_input"])["model_service"] != "observed" || recoveryMap(groups["binding"])["status"] != "passed" {
		t.Fatalf("groups=%v", recoveryCanonical(groups))
	}
	native := ""
	for _, call := range r.trace {
		if strings.Contains(call, "--entrypoint /opt/venv/bin/python") {
			native = call
		}
	}
	if !strings.Contains(native, "docker run --rm --pull never --network none --read-only --cap-drop ALL --security-opt no-new-privileges --memory 512m --cpus 1.5 --tmpfs /tmp:rw,nosuid,nodev,size=128m --env AIQL_VALIDATION_REPOSITORY_ROOT=/opt/aiql --entrypoint /opt/venv/bin/python "+r.f.image+" -B /opt/aiql/scripts/check-paper.py --native --json") || strings.Contains(native, "--mount") {
		t.Fatalf("native: %s", native)
	}
	if r.count("simulation-snapshot --context /opt/aiql/workspace/automation/agent-paper-observation-") != 1 || recoveryMap(groups["broker_snapshot"])["scope"] != "real_read_only_snapshot" || recoveryMap(groups["broker_snapshot"])["status"] != "passed" {
		t.Fatalf("read-only snapshot: %s", recoveryCanonical(groups["broker_snapshot"]))
	}
	if matches, _ := filepath.Glob(filepath.Join(r.f.paper(), "exports", "agent-paper-inputs", "qa", "validation-*")); len(matches) != 0 {
		t.Fatal("QA directory left behind", matches)
	}
	r.f.assertNoPrivateOutput()
}

func TestValidationBatchKeepsIndependentGroupsAndNeverInventsTheDependentIntraday(t *testing.T) {
	for _, failure := range []string{"native", "snapshot", "capture", "intraday_acceptance", "regime", "drift", "setup"} {
		r, c, expected := batchHost(t)
		r.f.cwd = filepath.Join(r.f.brokerDir, "releases", expected)
		switch failure {
		case "native", "capture":
			r.failure = failure
		case "setup":
			// The QA base cannot be created: the independent groups still run.
			base := filepath.Join(r.f.paper(), "exports", "agent-paper-inputs")
			if err := os.MkdirAll(base, 0o755); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(filepath.Join(base, "qa"), []byte("not a directory"), 0o644); err != nil {
				t.Fatal(err)
			}
		case "snapshot":
		case "intraday_acceptance":
			r.intradayAcceptance = recoveryObject{"status": "passed", "execution_scope": "isolated_intraday_selection_and_acceptance", "decision_action": "enter", "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "simulation": true, "live_effect": "none"}
		case "regime":
			r.failure = "acceptance"
			r.acceptanceStderr = "active daily selection rehearsal failed: fresh selector proposal differs from deterministic v2.1 Regime"
		case "drift":
			previousRuns := r.f.runs
			r.f.runs = func(cmd Command) (CommandResult, bool) {
				if strings.Contains(execText(cmd), "rehearse-active-selection") {
					r.f.writeContext(recoveryObject{"daily_context_schema_version": 1, "operational_release_id": "changed", "exact_image_digest": r.f.image})
				}
				return previousRuns(cmd)
			}
		}
		if failure == "snapshot" {
			previous := r.f.exec
			r.f.exec = func(cmd Command) (CommandResult, bool) {
				if strings.Contains(execText(cmd), "simulation-snapshot") {
					return CommandResult{ExitCode: 6, Stdout: recoveryCanonical(recoveryObject{"schema_version": "1", "tool": "broker", "command": "simulation-snapshot", "status": "error", "error": recoveryObject{"code": "broker_timeout", "message": "PRIVATE_BROKER_TRACE"}}), Stderr: []byte("PRIVATE_BROKER_TRACE")}, true
				}
				return previous(cmd)
			}
		}
		value, err := c.portfolioValidationBatch(context.Background(), expected)
		if err == nil || PublicError(err, nil).Code != "portfolio_validation_failed" || value["status"] != "incomplete_or_failed" {
			t.Fatalf("%s: value=%s err=%v", failure, recoveryCanonical(value), err)
		}
		groups := recoveryMap(value["groups"])
		premarket, intraday := recoveryMap(groups["premarket_input"]), recoveryMap(groups["intraday_input"])
		switch failure {
		case "native":
			if recoveryMap(groups["native"])["status"] != "failed" || premarket["status"] != "passed" || intraday["status"] != "passed" {
				t.Fatalf("native: %s", recoveryCanonical(groups))
			}
		case "snapshot":
			if recoveryMap(groups["broker_snapshot"])["reason"] != "read_only_snapshot_failed" || premarket["status"] != "passed" {
				t.Fatalf("snapshot: %s", recoveryCanonical(groups))
			}
		case "capture":
			if premarket["status"] != "failed" || premarket["failure_stage"] != "capture.premarket_validate" || premarket["error_code"] != "decision_context_mismatch" || premarket["model_service"] != "not_observed" || intraday["status"] != "not_run" || intraday["reason"] != "premarket_rehearsal_failed" {
				t.Fatalf("capture: %s", recoveryCanonical(groups))
			}
		case "intraday_acceptance":
			if premarket["status"] != "passed" || intraday["status"] != "failed" || intraday["failure_stage"] != "acceptance_receipt" || intraday["model_service"] != "observed" {
				t.Fatalf("intraday: %s", recoveryCanonical(groups))
			}
		case "regime":
			if premarket["failure_stage"] != "acceptance_runtime" || premarket["error_code"] != "selector_regime_mismatch" || intraday["status"] != "not_run" {
				t.Fatalf("regime: %s", recoveryCanonical(groups))
			}
		case "drift":
			if recoveryMap(groups["binding"])["status"] != "failed" || recoveryMap(groups["binding"])["reason"] != "runtime_binding_changed" {
				t.Fatalf("drift: %s", recoveryCanonical(groups))
			}
		case "setup":
			if recoveryMap(groups["native"])["status"] != "passed" || recoveryMap(groups["broker_snapshot"])["status"] != "passed" || premarket["status"] != "failed" || premarket["reason"] != "input_setup_failed" || premarket["model_service"] != "not_observed" || intraday["status"] != "not_run" || intraday["reason"] != "premarket_rehearsal_failed" {
				t.Fatalf("setup: %s", recoveryCanonical(groups))
			}
		}
		if raw := string(recoveryCanonical(value)); strings.Contains(raw, "PRIVATE") {
			t.Fatalf("%s leaked a trace: %s", failure, raw)
		}
		if matches, _ := filepath.Glob(filepath.Join(r.f.paper(), "exports", "agent-paper-inputs", "qa", "validation-*")); len(matches) != 0 {
			t.Fatalf("%s left a QA directory: %v", failure, matches)
		}
	}
}

func TestValidationBatchRecordsTheFallbackWorkerAndRefusesActiveServices(t *testing.T) {
	r, c, expected := batchHost(t)
	r.f.cwd = filepath.Join(r.f.brokerDir, "releases", expected)
	r.failure = "model"
	value, err := c.portfolioValidationBatch(context.Background(), expected)
	groups := recoveryMap(value["groups"])
	if err != nil || value["status"] != "passed" || recoveryMap(groups["premarket_input"])["model_service"] != "unavailable_fallback_used" || recoveryMap(groups["intraday_input"])["model_service"] != "unavailable_fallback_used" {
		t.Fatalf("value=%s err=%v", recoveryCanonical(value), err)
	}
	// A Paper service still running is not a paused Paper: nothing starts.
	r, c, expected = batchHost(t)
	r.f.cwd = filepath.Join(r.f.brokerDir, "releases", expected)
	r.f.servicesActive = true
	if _, err := c.portfolioValidationBatch(context.Background(), expected); err == nil || r.count("--entrypoint /opt/venv/bin/python") != 0 || r.count("capture-input") != 0 || r.count("simulation-snapshot") != 0 {
		t.Fatalf("active services: err=%v trace=%v", err, r.trace)
	}
}

func TestValidationBatchRefusesAnActiveOrUnknownRuntimeAndAStaleBroker(t *testing.T) {
	r, c, expected := batchHost(t)
	r.f.cwd = filepath.Join(r.f.brokerDir, "releases", "old")
	if _, err := c.portfolioValidationBatch(context.Background(), expected); err == nil || PublicError(err, nil).Code != "portfolio_validation_broker_mismatch" || r.count("--entrypoint /opt/venv/bin/python") != 0 {
		t.Fatalf("stale Broker process: %v", err)
	}
	r.f.cwd = filepath.Join(r.f.brokerDir, "releases", expected)
	r.f.timersActive = true
	if _, err := c.portfolioValidationBatch(context.Background(), expected); err == nil || r.count("--entrypoint /opt/venv/bin/python") != 0 || r.count("capture-input") != 0 {
		t.Fatalf("active Paper: %v", err)
	}
	r.f.timersActive = false
	if _, err := c.portfolioValidationBatch(context.Background(), strings.Repeat("9", 64)); err == nil || PublicError(err, nil).Code != "portfolio_validation_image_mismatch" {
		t.Fatalf("foreign image: %v", err)
	}
	// Without a retained Context only the two independent groups run.
	if err := os.Remove(filepath.Join(r.f.paper(), "runtime", deploymentContexts[0])); err != nil {
		t.Fatal(err)
	}
	value, err := c.portfolioValidationBatch(context.Background(), expected)
	groups := recoveryMap(value["groups"])
	if err == nil || recoveryMap(groups["native"])["status"] != "passed" || recoveryMap(groups["premarket_input"])["status"] != "not_run" || recoveryMap(groups["premarket_input"])["reason"] != "active_context_missing" || recoveryMap(groups["intraday_input"])["reason"] != "active_context_missing" {
		t.Fatalf("value=%s err=%v", recoveryCanonical(value), err)
	}
}
