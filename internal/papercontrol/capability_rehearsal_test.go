package papercontrol

import (
	"context"
	"database/sql"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// rehearsalFake answers every command of a selector rehearsal the way the
// Paper container and the isolated acceptance container would.
type rehearsalFake struct {
	f                         *hostFixture
	trace                     []string
	failure                   string
	acceptance, regime        recoveryObject
	snapshot                  recoveryObject
	acceptanceStderr          string
	intradayAcceptance        recoveryObject
	acceptanceWritesPremarket bool
}

func newRehearsalFake(t *testing.T) (*rehearsalFake, *Controller) {
	t.Helper()
	f, c := capabilityHost(t)
	f.marketDir(marketRootTMF)
	f.secret("OPENAI_API_KEY", "PRIVATE_OPENAI_KEY_VALUE\n")
	r := &rehearsalFake{f: f, snapshot: recoveryObject{"schema_version": 3, "cash_only_reason": "", "market_roots": []any{recoveryObject{"path": marketRootTMF, "file_count": 1}}}}
	r.acceptance = recoveryObject{"status": "passed", "execution_scope": "isolated_active_selection_and_acceptance", "selector_version": "2.0.0", "regime_spec_version": "3.0.0", "proposal_action": "cash", "decision_action": "cash", "active_regime_verified": false, "strategy_eligibility_verified": false, "cash_path_verified": true, "proposal_sha256": strings.Repeat("b", 64), "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "simulation": true, "live_effect": "none"}
	r.intradayAcceptance = recoveryObject{"status": "passed", "execution_scope": "isolated_intraday_selection_and_acceptance", "decision_action": "hold", "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "simulation": true, "live_effect": "none"}
	r.regime = recoveryObject{"status": "not_observed", "observation": recoveryObject{"regime_shadow_observation_schema_version": 1, "status": "not_observed", "reason": "shadow_indicators_unavailable", "trading_date": "2026-10-23", "source_product": "TX", "active_regime_observed": false, "spec_id": "", "spec_version": "", "spec_sha256": "", "selector_effect": "none", "paper_effect": "none", "live_effect": "none"}, "transaction_authority": false, "live_effect": "none"}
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
				return CommandResult{ExitCode: 1, Stderr: []byte("Agent Paper input capture failed closed: input capture premarket_validate: agent Paper decision invalid: daily context binding PRIVATE_TRACE")}, true
			}
			output := f.hostPath(decisionArg(cmd.Args, "--output"))
			if err := os.WriteFile(output, recoveryCanonical(r.snapshot), 0o600); err != nil {
				f.t.Fatal(err)
			}
			return CommandResult{}, true
		case strings.Contains(text, " paper-day regime-shadow "):
			return recoveryTestObject(r.regime), true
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
			if r.failure == "model" && (strings.Contains(text, "--proposal-mode runtime") || strings.Contains(text, "--proposal-mode codex")) {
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
			if strings.Contains(text, "--premarket-decision") {
				return recoveryTestObject(r.intradayAcceptance), true
			}
			if r.acceptanceWritesPremarket {
				for i, arg := range cmd.Args {
					if arg == "--mount" && strings.HasSuffix(cmd.Args[i+1], ",target=/run/aiql-qa") {
						qa := strings.TrimSuffix(strings.TrimPrefix(cmd.Args[i+1], "type=bind,source="), ",target=/run/aiql-qa")
						if err := os.MkdirAll(filepath.Join(qa, "accepted"), 0o770); err != nil {
							f.t.Fatal(err)
						}
						if err := os.WriteFile(filepath.Join(qa, "accepted", "premarket.json"), []byte(`{"action":"cash"}`), 0o600); err != nil {
							f.t.Fatal(err)
						}
						db, err := sql.Open("sqlite", "file:"+filepath.Join(qa, "accepted", "runtime.sqlite3"))
						if err != nil {
							f.t.Fatal(err)
						}
						if _, err := db.Exec("PRAGMA journal_mode=WAL; CREATE TABLE evidence(value TEXT); INSERT INTO evidence VALUES('accepted bytes')"); err != nil {
							f.t.Fatal(err)
						}
						_ = db.Close()
					}
				}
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
	report, err := c.rehearseDecision(context.Background(), "premarket", decisionContextPath, filepath.Join(r.f.paper(), "runtime", deploymentContexts[0]), "release-r5", false, "release-r5")
	if err != nil || report.mode != "runtime" || report.active == nil || report.regime == nil || report.stage != "cleanup" {
		t.Fatalf("report=%+v err=%v", report, err)
	}
	// Producer, archive, capture, worker, acceptance, shadow in that order.
	joined := strings.Join(r.trace, "\n")
	for _, step := range []string{" data ensure --dataset futures-daily --product TMF ", " paper-day capture-input --environment paper --db /var/lib/aiql/runtime.sqlite3 --repository-root /opt/aiql --task-context /var/lib/aiql/agent-paper-runtime-context.json --phase premarket --market-bundle-sha256 ", " --operation-log-db /opt/aiql/workspace/exports/agent-paper-inputs/qa/release-r5/capture-trace.sqlite3 --output /opt/aiql/workspace/exports/agent-paper-inputs/qa/release-r5/premarket.input.json.pending --failed-market-roots " + marketRootTXInstitute, " --label aiql.paper.component=decision ", " rehearse-active-selection --environment development --repository-root /opt/aiql --db /run/aiql-source/runtime.sqlite3 --task-context /run/aiql-context.json --input-snapshot /run/aiql-input.json --proposal /run/aiql-proposal.json", " paper-day regime-shadow --environment development --repository-root /opt/aiql --trading-date 2026-10-23 --proposal /opt/aiql/workspace/exports/agent-paper-inputs/qa/release-r5/premarket-output/paper-decision.json"} {
		if !strings.Contains(joined, step) {
			t.Fatalf("missing step %q in %v", step, r.trace)
		}
	}
	if !(strings.Index(joined, "data ensure") < strings.Index(joined, "capture-input") && strings.Index(joined, "capture-input") < strings.Index(joined, "component=decision") && strings.Index(joined, "component=decision") < strings.Index(joined, "rehearse-active-selection") && strings.Index(joined, "rehearse-active-selection") < strings.Index(joined, "regime-shadow")) {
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
	// The release activation receives the two evidence objects.
	raw, err := c.capability(context.Background(), "rehearse-selector", 25*60e9, decisionContextPath, filepath.Join(r.f.paper(), "runtime", deploymentContexts[0]), "release-r5")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := deploymentActiveEvidence(raw.Stdout); err != nil {
		t.Fatal(err)
	}
	if _, err := deploymentRegimeEvidence(raw.Stdout); err != nil {
		t.Fatal(err)
	}
	r.f.assertNoPrivateOutput()
}

func TestRehearseSelectorFailuresStopBeforeTheWorkerAndKeepOnlyFixedCodes(t *testing.T) {
	for _, tc := range []struct{ failure, stage, code string }{
		{"capture", "capture.premarket_validate", "decision_context_mismatch"},
		{"worker", "worker", "rehearsal_step_failed"},
		{"acceptance", "acceptance_runtime", "selector_regime_mismatch"},
	} {
		r, c := newRehearsalFake(t)
		r.failure = tc.failure
		r.acceptanceStderr = "active daily selection rehearsal failed: fresh proposal differs from the deterministic v3 Regime"
		report, err := c.rehearseDecision(context.Background(), "premarket", decisionContextPath, filepath.Join(r.f.paper(), "runtime", deploymentContexts[0]), "release-r5", true, "validation-abcdefghijkl")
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
	report, err := c.rehearseDecision(context.Background(), "premarket", decisionContextPath, filepath.Join(r.f.paper(), "runtime", deploymentContexts[0]), "release-r5", false, "release-r5")
	if err != nil || report.mode != "fallback" || r.count("--proposal-mode fallback") != 1 {
		t.Fatalf("report=%+v err=%v", report, err)
	}
	// A legacy Context has no fallback and goes through the real receiving gate.
	r, c = newRehearsalFake(t)
	r.f.writeContext(recoveryObject{"context_schema_version": 3, "operational_release_id": "fixture-release"})
	r.f.exec = func(cmd Command) (CommandResult, bool) {
		text := execText(cmd)
		r.trace = append(r.trace, text)
		switch {
		case strings.Contains(text, "/tools/market/bin/market.py "):
			return recoveryTestObject(recoveryObject{"status": "ok"}), true
		case strings.Contains(text, " paper-day capture-input "):
			if err := os.WriteFile(r.f.hostPath(decisionArg(cmd.Args, "--output")), recoveryCanonical(r.snapshot), 0o600); err != nil {
				r.f.t.Fatal(err)
			}
			return CommandResult{}, true
		case strings.Contains(text, " paper-day accept-decision --environment development --repository-root /opt/aiql --task-context /var/lib/aiql/agent-paper-runtime-context.json --require-runtime-image --input-snapshot /opt/aiql/workspace/exports/agent-paper-inputs/qa/release-r5/premarket.input.json --decision /opt/aiql/workspace/exports/agent-paper-inputs/qa/release-r5/premarket-output/paper-decision.json"):
			return CommandResult{}, true
		}
		return CommandResult{}, false
	}
	r.f.marketDir(marketRootTXInstitute)
	report, err = c.rehearseDecision(context.Background(), "premarket", decisionContextPath, filepath.Join(r.f.paper(), "runtime", deploymentContexts[0]), "release-r5", false, "release-r5")
	if err != nil || report.active != nil || r.count("rehearse-active-selection") != 0 || r.count("accept-decision") != 1 {
		t.Fatalf("report=%+v err=%v trace=%v", report, err, r.trace)
	}
	r.failure = "model"
	if _, err := c.rehearseDecision(context.Background(), "premarket", decisionContextPath, filepath.Join(r.f.paper(), "runtime", deploymentContexts[0]), "release-r5", false, "release-r5"); err == nil || r.count("--proposal-mode fallback") != 0 {
		t.Fatalf("legacy rehearsal used the fallback: %v", err)
	}
	// A legacy producer failure is strict: it stops before any capture.
	r.trace, r.failure = nil, ""
	previous := r.f.exec
	r.f.exec = func(cmd Command) (CommandResult, bool) {
		if strings.Contains(execText(cmd), "/tools/market/bin/market.py ") {
			r.trace = append(r.trace, execText(cmd))
			return CommandResult{ExitCode: 6, Stdout: []byte(`{"status":"error","error":{"code":"finmind_http_error"}}`)}, true
		}
		return previous(cmd)
	}
	report, err = c.rehearseDecision(context.Background(), "premarket", decisionContextPath, filepath.Join(r.f.paper(), "runtime", deploymentContexts[0]), "release-r5", false, "release-r5")
	if err == nil || report.failureStage != "market_sync" || r.count("capture-input") != 0 {
		t.Fatalf("report=%+v err=%v trace=%v", report, err, r.trace)
	}
}

func TestRehearsePairedPhasesKeepThePremarketUntilTheIntradayCleanup(t *testing.T) {
	r, c := newRehearsalFake(t)
	r.acceptanceWritesPremarket = true
	// The intraday archive is strict: every listed root must be present.
	r.f.marketDir(marketRootTXInstitute)
	contextHost := filepath.Join(r.f.paper(), "runtime", deploymentContexts[0])
	qa := r.qaRoot("validation-abcdefghijkl")
	report, err := c.rehearseDecision(context.Background(), "premarket", decisionContextPath, contextHost, "fixture-release", true, "validation-abcdefghijkl")
	if err != nil || report.active == nil {
		t.Fatalf("report=%+v err=%v", report, err)
	}
	if _, err := os.Stat(filepath.Join(qa, "premarket-output", "paper-decision.json")); err != nil {
		t.Fatal("premarket output not retained for the paired intraday", err)
	}
	if !strings.Contains(strings.Join(r.trace, "\n"), " --mount type=bind,source="+qa+",target=/run/aiql-qa ") || !strings.Contains(strings.Join(r.trace, "\n"), " --output /run/aiql-qa/accepted") {
		t.Fatalf("premarket acceptance did not keep its state: %v", r.trace)
	}
	r.trace = nil
	report, err = c.rehearseDecision(context.Background(), "intraday", decisionContextPath, contextHost, "fixture-release", true, "validation-abcdefghijkl")
	if err != nil || report.accepted == nil || report.active != nil {
		t.Fatalf("intraday report=%+v err=%v", report, err)
	}
	joined := strings.Join(r.trace, "\n")
	if strings.Contains(joined, "market.py") || !strings.Contains(joined, " --db /opt/aiql/workspace/exports/agent-paper-inputs/qa/validation-abcdefghijkl/accepted/runtime.sqlite3 ") || !strings.Contains(joined, " --decision /opt/aiql/workspace/exports/agent-paper-inputs/qa/validation-abcdefghijkl/accepted/premarket.json") || !strings.Contains(joined, " --mount type=bind,source="+filepath.Join(qa, "accepted")+",target=/run/aiql-accepted,readonly ") || !strings.Contains(joined, " --db /run/aiql-accepted/runtime.sqlite3 ") || !strings.Contains(joined, " --premarket-decision /run/aiql-accepted/premarket.json") {
		t.Fatalf("intraday: %v", r.trace)
	}
	if _, err := os.Lstat(qa); !os.IsNotExist(err) {
		t.Fatal("paired outputs not cleaned")
	}
}

func TestReadonlyRehearsalDatabaseClosesTheWalOnlyForTheOwnedQADatabase(t *testing.T) {
	f, c := capabilityHost(t)
	base := filepath.Join(f.paper(), "exports", "agent-paper-inputs", "qa")
	root := filepath.Join(base, "validation-abcdefghijkl")
	if err := os.MkdirAll(filepath.Join(root, "accepted"), 0o770); err != nil {
		t.Fatal(err)
	}
	database := filepath.Join(root, "accepted", "runtime.sqlite3")
	db, err := sql.Open("sqlite", "file:"+database)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := db.Exec("PRAGMA journal_mode=WAL; CREATE TABLE evidence(value TEXT); INSERT INTO evidence VALUES('accepted bytes')"); err != nil {
		t.Fatal(err)
	}
	if err := db.Close(); err != nil {
		t.Fatal(err)
	}
	if err := c.prepareReadonlyRehearsalDatabase(root); err != nil {
		t.Fatal(err)
	}
	reader, err := sql.Open("sqlite", "file:"+database+"?mode=ro")
	if err != nil {
		t.Fatal(err)
	}
	var mode, value string
	if err := reader.QueryRow("PRAGMA journal_mode").Scan(&mode); err != nil || mode != "delete" {
		t.Fatalf("mode=%s err=%v", mode, err)
	}
	if err := reader.QueryRow("SELECT value FROM evidence").Scan(&value); err != nil || value != "accepted bytes" {
		t.Fatalf("value=%s err=%v", value, err)
	}
	_ = reader.Close()
	for _, suffix := range []string{"-wal", "-shm"} {
		if _, err := os.Lstat(database + suffix); err == nil {
			t.Fatal("WAL sidecar kept", suffix)
		}
	}
	// A busy writer keeps its WAL: the preparation refuses instead of overriding.
	writer, err := sql.Open("sqlite", "file:"+database)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := writer.Exec("PRAGMA journal_mode=WAL"); err != nil {
		t.Fatal(err)
	}
	tx, err := writer.Begin()
	if err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec("INSERT INTO evidence VALUES('pending writer')"); err != nil {
		t.Fatal(err)
	}
	if err := c.prepareReadonlyRehearsalDatabase(root); err == nil {
		t.Fatal("active writer overridden")
	}
	_ = tx.Rollback()
	_ = writer.Close()
	// Only a nonce-named QA root directly under the fixed base with a regular
	// database is accepted; a symlinked database never changes the canonical one.
	canonical := filepath.Join(f.paper(), "runtime", "runtime.sqlite3")
	if err := os.WriteFile(canonical, []byte("canonical must not change"), 0o600); err != nil {
		t.Fatal(err)
	}
	linked := filepath.Join(base, "validation-mnopqrstuvwx")
	if err := os.MkdirAll(filepath.Join(linked, "accepted"), 0o770); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(canonical, filepath.Join(linked, "accepted", "runtime.sqlite3")); err != nil {
		t.Fatal(err)
	}
	for _, target := range []string{linked, f.paper(), filepath.Join(base, "probe"), filepath.Join(f.root, "validation-abcdefghijkl")} {
		if err := c.prepareReadonlyRehearsalDatabase(target); err == nil {
			t.Fatal("accepted", target)
		}
	}
	if raw, _ := os.ReadFile(canonical); string(raw) != "canonical must not change" {
		t.Fatal("canonical database changed")
	}
}

func TestRehearseOffsessionHasNoNetworkBrokerOrTradingCapability(t *testing.T) {
	f, c := capabilityHost(t)
	f.marketDir(marketRootTMF)
	replay := recoveryObject{"status": "passed", "execution_scope": "isolated_selection_and_acceptance", "selector_version": "2.0.0", "regime_binding_version": "3.0.0", "strategy_eligibility_verified": true, "decision_action": "cash", "proposal_sha256": strings.Repeat("b", 64), "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "trading_date": "2026-10-21", "replay_anchor": "2026-10-22", "replay_age_days": 1, "historical_regime_binding_verified": true, "canonical_shadow_reused": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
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
	for _, key := range []string{"selector_version", "regime_binding_version", "strategy_eligibility_verified", "decision_action", "historical_regime_binding_verified", "canonical_shadow_reused"} {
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
		{"acceptance", " rehearse-active-selection ", "regime-shadow"},
		{"runtime worker", "--proposal-mode runtime", "--proposal-mode fallback"},
	} {
		r, c := newRehearsalFake(t)
		contextHost := filepath.Join(r.f.paper(), "runtime", deploymentContexts[0])
		r.f.lose = func(text string) bool { return strings.Contains(text, tc.lost) }
		if _, err := c.rehearseDecision(context.Background(), "premarket", decisionContextPath, contextHost, "release-r5", false, "release-r5"); err == nil || !c.commandLost || r.count(tc.absent) != 0 {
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
