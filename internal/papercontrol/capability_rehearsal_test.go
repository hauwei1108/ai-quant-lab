package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// rehearsalFake answers every command of a selector rehearsal the way the
// Paper container and the isolated acceptance container would.
type rehearsalFake struct {
	f                *hostFixture
	trace            []string
	failure          string
	acceptance       recoveryObject
	snapshot         recoveryObject
	acceptanceStderr string
}

func newRehearsalFake(t *testing.T) (*rehearsalFake, *Controller) {
	t.Helper()
	f, c := capabilityHost(t)
	f.marketDir(marketRootTMF)
	f.secret("OPENAI_API_KEY", "PRIVATE_OPENAI_KEY_VALUE\n")
	r := &rehearsalFake{f: f, snapshot: recoveryObject{"schema_version": 3, "cash_only_reason": "", "market_roots": []any{recoveryObject{"path": marketRootTMF, "file_count": 1}}}}
	r.acceptance = recoveryObject{"status": "passed", "execution_scope": "isolated_active_selection_and_acceptance", "regime_spec_version": "3.0.0", "proposal_action": "cash", "decision_action": "cash", "active_regime_verified": false, "strategy_eligibility_verified": false, "cash_path_verified": true, "proposal_sha256": strings.Repeat("b", 64), "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "simulation": true, "live_effect": "none"}
	f.exec = func(cmd Command) (CommandResult, bool) {
		text := execText(cmd)
		r.trace = append(r.trace, text)
		switch {
		case strings.Contains(text, " paper-day market-roots "):
			return recoveryTestObject(recoveryObject{"market_roots": []any{marketRootTMF, marketRootTXInstitute}, "available_market_roots": []any{marketRootTMF}, "daily_selection": true}), true
		case strings.Contains(text, "/tools/market/bin/market.py "):
			if r.failure == "sync" {
				return CommandResult{ExitCode: 6, Stdout: []byte(`{"status":"error","error":{"code":"finmind_http_error"}}`)}, true
			}
			return recoveryTestObject(recoveryObject{"status": "ok"}), true
		case strings.Contains(text, " paper-day capture-input "):
			if r.failure == "capture" {
				return CommandResult{ExitCode: 1, Stderr: []byte("Agent Paper input capture failed closed: input capture context: agent Paper decision invalid: daily context binding PRIVATE_TRACE")}, true
			}
			output := f.hostPath(decisionArg(cmd.Args, "--output"))
			if err := os.WriteFile(output, recoveryCanonical(r.snapshot), 0o600); err != nil {
				f.t.Fatal(err)
			}
			return CommandResult{}, true
		case strings.Contains(text, " paper-day accept-decision "):
			if r.failure == "handoff" {
				return CommandResult{ExitCode: 1, Stderr: []byte("agent Paper decision invalid: hard limits PRIVATE_TRACE")}, true
			}
			return CommandResult{}, true
		}
		return CommandResult{}, false
	}
	f.runs = func(cmd Command) (CommandResult, bool) {
		text := execText(cmd)
		r.trace = append(r.trace, text)
		switch {
		case strings.Contains(text, " --label aiql.paper.component=decision "):
			if r.failure == "model" && (strings.Contains(text, "--proposal-mode runtime")) {
				return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_MODEL_TRACE")}, true
			}
			if r.failure == "worker" {
				return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_MODEL_TRACE")}, true
			}
			for i, arg := range cmd.Args {
				if arg == "--mount" && strings.HasSuffix(cmd.Args[i+1], ",dst="+modelOutputMount) {
					source := strings.TrimSuffix(strings.TrimPrefix(strings.SplitN(cmd.Args[i+1], ",", 2)[1], "src="), ",dst="+modelOutputMount)
					if err := os.WriteFile(filepath.Join(source, "paper-decision.json"), []byte(`{"action":"cash"}`), 0o600); err != nil {
						f.t.Fatal(err)
					}
				}
			}
			return CommandResult{}, true
		case strings.Contains(text, " rehearse-active-selection "):
			if r.failure == "acceptance" {
				return CommandResult{ExitCode: 1, Stderr: []byte(r.acceptanceStderr + " PRIVATE_MODEL_TRACE")}, true
			}
			return recoveryTestObject(r.acceptance), true
		}
		return CommandResult{}, false
	}
	return r, c
}

func (r *rehearsalFake) count(fragment string) int {
	count := 0
	for _, call := range r.trace {
		if strings.Contains(call, fragment) {
			count++
		}
	}
	return count
}

func (r *rehearsalFake) qaRoot(id string) string {
	return filepath.Join(r.f.paper(), "exports", "agent-paper-inputs", "qa", id)
}

func TestRehearseSelectorRunsProducersCaptureWorkerAndIsolatedAcceptance(t *testing.T) {
	r, c := newRehearsalFake(t)
	report, err := c.rehearseDecision(context.Background(), decisionContextPath, filepath.Join(r.f.paper(), "runtime", deploymentContexts[0]), "release-r5", "release-r5")
	if err != nil || report.mode != "runtime" || report.active == nil || report.stage != "cleanup" {
		t.Fatalf("report=%+v err=%v", report, err)
	}
	// Producer, archive, capture, worker, acceptance in that order.
	joined := strings.Join(r.trace, "\n")
	for _, step := range []string{" data ensure --dataset futures-daily --product TMF ", " paper-day capture-input --environment paper --db /var/lib/aiql/runtime.sqlite3 --repository-root /opt/aiql --task-context /var/lib/aiql/agent-paper-runtime-context.json --phase premarket --market-bundle-sha256 ", " --operation-log-db /opt/aiql/workspace/exports/agent-paper-inputs/qa/release-r5/capture-trace.sqlite3 --output /opt/aiql/workspace/exports/agent-paper-inputs/qa/release-r5/premarket.input.json.pending --failed-market-roots " + marketRootTXInstitute, " --label aiql.paper.component=decision ", " rehearse-active-selection --environment development --repository-root /opt/aiql --db /run/aiql-source/runtime.sqlite3 --task-context /run/aiql-context.json --input-snapshot /run/aiql-input.json --proposal /run/aiql-proposal.json"} {
		if !strings.Contains(joined, step) {
			t.Fatalf("missing step %q in %v", step, r.trace)
		}
	}
	if !(strings.Index(joined, "data ensure") < strings.Index(joined, "capture-input") && strings.Index(joined, "capture-input") < strings.Index(joined, "component=decision") && strings.Index(joined, "component=decision") < strings.Index(joined, "rehearse-active-selection") && !strings.Contains(joined, "regime-shadow")) {
		t.Fatalf("order: %v", r.trace)
	}
	acceptance := ""
	for _, call := range r.trace {
		if strings.Contains(call, "rehearse-active-selection") {
			acceptance = call
		}
	}
	qa := r.qaRoot("release-r5")
	for _, want := range []string{"docker run --rm --pull never --network none --read-only --user 10001:10001 --cap-drop ALL --security-opt no-new-privileges:true --pids-limit 128 --memory 512m --env AIQL_IMAGE_DIGEST=" + r.f.image + " --env AIQL_DAILY_REHEARSAL_ISOLATED=1 ", " --tmpfs /opt/aiql/workspace/signals:", " --tmpfs /opt/aiql/workspace/automation/agent-paper-inbox:", " --mount type=bind,source=" + filepath.Join(r.f.cfg.Root, "sqlite-snapshots", "snapshot-"), ",target=/run/aiql-source,readonly ", " --mount type=bind,source=" + filepath.Join(qa, "premarket.input.json") + ",target=/run/aiql-input.json,readonly ", " --mount type=bind,source=" + filepath.Join(qa, "premarket-output", "paper-decision.json") + ",target=/run/aiql-proposal.json,readonly ", " --mount type=bind,src=" + filepath.Join(r.f.paper(), filepath.FromSlash(marketRootTMF)) + ",dst=/opt/aiql/" + marketRootTMF + ",readonly ", " --tmpfs /opt/aiql/" + marketRootTXInstitute + ":ro,noexec,nosuid,nodev,size=1m "} {
		if !strings.Contains(acceptance, want) {
			t.Fatalf("acceptance lacks %q:\n%s", want, acceptance)
		}
	}
	if strings.Contains(acceptance, "/run/aiql-broker") || strings.Contains(acceptance, "--output /run/aiql-qa") || strings.Contains(acceptance, "quant-host-tool") {
		t.Fatalf("acceptance carries forbidden capability: %s", acceptance)
	}
	if _, err := os.Lstat(qa); !os.IsNotExist(err) {
		t.Fatal("QA directory kept after a release rehearsal")
	}
	// The release activation receives the selector evidence.
	raw, err := c.capability(context.Background(), "rehearse-selector", 25*60e9, decisionContextPath, filepath.Join(r.f.paper(), "runtime", deploymentContexts[0]), "release-r5")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := deploymentActiveEvidence(raw.Stdout); err != nil {
		t.Fatal(err)
	}
	r.f.assertNoPrivateOutput()
}

func TestRehearseSelectorFailuresStopBeforeTheWorkerAndKeepOnlyFixedCodes(t *testing.T) {
	for _, tc := range []struct{ failure, stage, code string }{
		{"capture", "capture.context", "decision_context_mismatch"},
		{"worker", "worker", "rehearsal_step_failed"},
		{"acceptance", "acceptance_runtime", "selector_regime_mismatch"},
	} {
		r, c := newRehearsalFake(t)
		r.failure = tc.failure
		r.acceptanceStderr = "active daily selection rehearsal failed: fresh proposal differs from the deterministic v3 Regime"
		report, err := c.rehearseDecision(context.Background(), decisionContextPath, filepath.Join(r.f.paper(), "runtime", deploymentContexts[0]), "release-r5", "validation-abcdefghijkl")
		if err == nil || report.failureStage != tc.stage || report.errorCode != tc.code {
			t.Fatalf("%s: report=%+v err=%v", tc.failure, report, err)
		}
		if tc.failure == "capture" {
			if r.count("component=decision") != 0 || r.count("rehearse-active-selection") != 0 {
				t.Fatalf("%s reached the worker: %v", tc.failure, r.trace)
			}
		}
		if tc.failure == "worker" && report.mode != "fallback" {
			t.Fatalf("daily rehearsal did not try the fallback: %+v", report)
		}
		if strings.Contains(err.Error(), "PRIVATE") || strings.Contains(report.errorCode, "PRIVATE") {
			t.Fatal("private trace escaped")
		}
		r.f.assertNoPrivateOutput()
	}
	// The model failing once uses the deterministic fallback for the daily
	// Context and the rehearsal still passes with the fallback recorded.
	r, c := newRehearsalFake(t)
	r.failure = "model"
	report, err := c.rehearseDecision(context.Background(), decisionContextPath, filepath.Join(r.f.paper(), "runtime", deploymentContexts[0]), "release-r5", "release-r5")
	if err != nil || report.mode != "fallback" || r.count("--proposal-mode fallback") != 1 {
		t.Fatalf("report=%+v err=%v", report, err)
	}
	// A retired single-strategy Context is refused before any producer runs.
	r, c = newRehearsalFake(t)
	r.f.writeContext(recoveryObject{"context_schema_version": 3, "operational_release_id": "fixture-release"})
	report, err = c.rehearseDecision(context.Background(), decisionContextPath, filepath.Join(r.f.paper(), "runtime", deploymentContexts[0]), "release-r5", "release-r5")
	if err == nil || PublicError(err, nil).Code != "paper_rehearsal_context_invalid" || len(r.trace) != 0 {
		t.Fatalf("report=%+v err=%v trace=%v", report, err, r.trace)
	}
}

func TestRehearseOffsessionHasNoNetworkBrokerOrTradingCapability(t *testing.T) {
	f, c := capabilityHost(t)
	f.marketDir(marketRootTMF)
	replay := recoveryObject{"status": "passed", "execution_scope": "isolated_selection_and_acceptance", "regime_binding_version": "3.0.0", "strategy_eligibility_verified": true, "decision_action": "cash", "proposal_sha256": strings.Repeat("b", 64), "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "trading_date": "2026-10-21", "replay_anchor": "2026-10-22", "replay_age_days": 1, "historical_regime_binding_verified": true, "canonical_shadow_reused": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
	seen, snapshot := "", ""
	f.runs = func(cmd Command) (CommandResult, bool) {
		seen = execText(cmd)
		snapshot = snapshotJournal(f.t, cmd.Args, "/run/aiql-source")
		return recoveryTestObject(replay), true
	}
	f.exec = func(cmd Command) (CommandResult, bool) {
		if strings.Contains(execText(cmd), " paper-day market-roots ") {
			return recoveryTestObject(recoveryObject{"market_roots": []any{marketRootTMF, marketRootTXInstitute}, "available_market_roots": []any{marketRootTMF}, "daily_selection": true}), true
		}
		f.t.Fatal("off-session rehearsal reached the Paper container", execText(cmd))
		return CommandResult{}, false
	}
	contextHost := filepath.Join(f.paper(), "runtime", deploymentContexts[0])
	value, err := c.rehearseOffsession(context.Background(), contextHost, "release-r5", "2026-10-22")
	if err != nil || value["status"] != "passed" {
		t.Fatalf("value=%v err=%v", value, err)
	}
	// It read a rollback-journal snapshot of the canonical SQLite, removed
	// after the run, never the canonical WAL file itself.
	if left := snapshotsLeft(t, f.cfg.Root); snapshot != "rollback:1" || left != 0 || strings.Contains(seen, "source="+filepath.Join(f.paper(), "runtime")+",") {
		t.Fatalf("snapshot=%s left=%d run=%s", snapshot, left, seen)
	}
	for _, want := range []string{" --network none ", " --tmpfs /opt/aiql/workspace/signals:", " --tmpfs /opt/aiql/workspace/automation/agent-paper-inbox:", " --mount type=bind,src=" + filepath.Join(f.paper(), filepath.FromSlash(marketRootTMF)) + ",dst=/opt/aiql/" + marketRootTMF + ",readonly ", " rehearse-offsession-selection --environment development --repository-root /opt/aiql --db /run/aiql-source/runtime.sqlite3 --task-context /run/aiql-context.json --trading-date 2026-10-22"} {
		if !strings.Contains(seen, want) {
			t.Fatalf("lacks %q: %s", want, seen)
		}
	}
	if strings.Contains(seen, "quant-host-tool") || strings.Contains(strings.ToLower(seen), "order") || strings.Contains(seen, marketRootTXInstitute) {
		t.Fatalf("forbidden content: %s", seen)
	}
	// The historical-control-incompatible receipt is accepted as not observed;
	// an order or a dropped guard is not.
	unavailable := recoveryObject{}
	for key, item := range replay {
		unavailable[key] = item
	}
	unavailable["status"], unavailable["reason"] = "not_observed", "historical_control_incompatible"
	for _, key := range []string{"regime_binding_version", "strategy_eligibility_verified", "decision_action", "historical_regime_binding_verified", "canonical_shadow_reused"} {
		delete(unavailable, key)
	}
	replay = unavailable
	if value, err := c.rehearseOffsession(context.Background(), contextHost, "release-r5", "2026-10-22"); err != nil || value["status"] != "not_observed" {
		t.Fatalf("value=%v err=%v", value, err)
	}
	replay["orders_submitted"] = 1
	if _, err := c.rehearseOffsession(context.Background(), contextHost, "release-r5", "2026-10-22"); err == nil {
		t.Fatal("submitted order accepted")
	}
	if _, err := c.rehearseOffsession(context.Background(), contextHost, "../release", "2026-10-22"); err == nil {
		t.Fatal("release id accepted")
	}
	// A receipt anchored to another day than the one asked for is refused.
	replay["orders_submitted"] = 0
	replay["trading_date"], replay["replay_anchor"] = "2026-10-22", "2026-10-23"
	if _, err := c.rehearseOffsession(context.Background(), contextHost, "release-r5", "2026-10-22"); err == nil || PublicError(err, nil).Code != "paper_offsession_rehearsal_invalid" {
		t.Fatalf("foreign anchor accepted: %v", err)
	}
}

// A container command the runner gave up on may still be running inside the
// Paper container or as an isolated container: the rehearsal stops, nothing
// else runs beside it, and the deployment holds instead of failing known.
func TestLostContainerCommandsHoldTheActivationInsteadOfFailingKnown(t *testing.T) {
	for _, tc := range []struct{ name, lost, absent string }{
		{"producer", "--dataset institutional-derivatives", "capture-input"},
		{"acceptance", " rehearse-active-selection ", "paper-day accept-decision"},
		{"runtime worker", "--proposal-mode runtime", "--proposal-mode fallback"},
	} {
		r, c := newRehearsalFake(t)
		contextHost := filepath.Join(r.f.paper(), "runtime", deploymentContexts[0])
		r.f.lose = func(text string) bool { return strings.Contains(text, tc.lost) }
		if _, err := c.rehearseDecision(context.Background(), decisionContextPath, contextHost, "release-r5", "release-r5"); err == nil || !c.commandLost || r.count(tc.absent) != 0 {
			t.Fatalf("%s: err=%v lost=%v trace=%v", tc.name, err, c.commandLost, r.trace)
		}
		d, err := NewDeployment(r.f.cfg)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := d.capability(context.Background(), "rehearse-selector", 25*time.Minute, "paper_selector_rehearsal_failed", decisionContextPath, contextHost, "release-r5"); err == nil || !deploymentUnsafeError(err) || PublicError(err, nil).Code != "paper_release_terminal_unknown" {
			t.Fatalf("%s: deployment err=%v", tc.name, err)
		}
	}
	// A lost worker is an interruption for its owner, never a classified refusal.
	f, c, args := modelHost(t)
	decisionFake(f, 0)
	f.lose = func(text string) bool { return strings.Contains(text, "--label aiql.paper.component=decision") }
	if _, err := c.runModelCapability(context.Background(), 8*time.Minute, args...); err == nil || PublicError(err, nil).Code != "model_process_interrupted" || !c.commandLost {
		t.Fatalf("lost worker: %v lost=%v", err, c.commandLost)
	}
}
