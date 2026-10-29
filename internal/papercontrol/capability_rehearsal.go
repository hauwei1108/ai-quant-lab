package papercontrol

import (
	"context"
	"database/sql"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	_ "modernc.org/sqlite"
)

// The zero-order selector rehearsals: the same producers as a Paper day
// (market sync, capture-input, the isolated model worker), then the Runtime's
// isolated acceptance in a container with no network, no Broker socket and no
// canonical SQLite write. Nothing here reaches the trading inbox, Risk or
// Broker execution; every output stays in a private QA directory that is
// removed once its paired phase has used it.

var (
	rosterPath         = regexp.MustCompile(`^workspace/automation/runtime-control/rosters/[A-Za-z0-9._-]+[.]json$`)
	rehearsalReleaseID = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`)
	validationQARoot   = regexp.MustCompile(`^validation-[A-Za-z0-9]{12}$`)
)

// rehearsalReport is what a rehearsal leaves behind for its caller: the last
// stage reached, the model mode that produced the proposal, the acceptance
// evidence, and on failure the fixed stage and error classification the
// validation batch publishes (never the Tool's own output).
type rehearsalReport struct {
	stage, mode              string
	active, regime, accepted recoveryObject
	failureStage, errorCode  string
}

// rehearsalFailureCode reduces a failed step's output to one of the fixed
// classifications the Owner may see; the output itself never leaves.
func rehearsalFailureCode(output string) string {
	for _, rule := range []struct{ needle, code string }{
		{"agent Paper decision invalid: daily context binding", "decision_context_mismatch"},
		{"agent Paper decision invalid: daily release binding", "decision_release_mismatch"},
		{"agent Paper decision invalid: daily selected strategy", "decision_strategy_mismatch"},
		{"agent Paper decision invalid: daily input binding", "decision_input_mismatch"},
		{"agent Paper decision invalid: frozen signal binding", "decision_signal_mismatch"},
		{"agent Paper decision invalid: opening gap filter differs", "decision_gap_mismatch"},
		{"agent Paper decision invalid: required opening gap filter missing", "decision_gap_missing"},
		{"agent Paper decision invalid: account stop overlay mismatch", "decision_stop_mismatch"},
		{"agent Paper decision invalid: protective stop exceeds hard loss limit", "decision_stop_exceeds_limit"},
		{"agent Paper decision invalid: strategy definition drift", "strategy_definition_drift"},
		{"agent Paper decision invalid: strategy state drift", "strategy_state_drift"},
		{"agent Paper decision invalid: hard limits", "decision_hard_limits_invalid"},
		{"agent Paper decision invalid: stale or future decision", "decision_stale_or_future"},
		{"agent Paper decision invalid: intraday input binding", "intraday_input_binding_invalid"},
		{"agent Paper decision invalid: intraday quote identity", "intraday_quote_identity_invalid"},
		{"agent Paper decision invalid: intraday quote freshness", "intraday_quote_stale_or_future"},
		{"agent Paper decision invalid: intraday quote prices", "intraday_quote_prices_invalid"},
		{"agent Paper decision invalid: market evidence drift", "market_evidence_drift"},
		{"agent Paper decision invalid: candidate availability", "candidate_availability_invalid"},
		{"fresh proposal differs from the deterministic v3 Regime", "selector_regime_mismatch"},
		{"market input binding is invalid", "market_input_invalid"},
		{"canonical premarket input", "premarket_binding_invalid"},
		{"agent Paper decision invalid", "invalid_decision"},
	} {
		if strings.Contains(output, rule.needle) {
			return rule.code
		}
	}
	lower := strings.ToLower(output)
	if strings.Contains(lower, "readonly database") || strings.Contains(lower, "read-only database") || strings.Contains(lower, "disk i/o error") {
		return "sqlite_read_failed"
	}
	if strings.Contains(output, "Error response from daemon") {
		return "container_failed"
	}
	return "rehearsal_step_failed"
}

// rehearsalCaptureStage names the capture sub-stage the Runtime rejected.
func rehearsalCaptureStage(output string) string {
	for _, stage := range []string{"configuration", "calendar", "context", "premarket_load", "premarket_validate", "premarket_select_context", "broker_context", "broker_snapshot", "market_evidence", "strategy_binding", "intraday_quote", "premarket_binding", "validation", "write"} {
		if strings.Contains(output, "input capture "+stage+":") {
			return "capture." + stage
		}
	}
	return "capture"
}

func (r *rehearsalReport) failed(stage string, output string, err error) error {
	r.failureStage = stage
	if stage == "capture" {
		r.failureStage = rehearsalCaptureStage(output)
	}
	r.errorCode = rehearsalFailureCode(output)
	return err
}

// receiptObject decodes the final stdout line of an isolated run with exact
// integers, the way the activation reads the same receipt again.
func receiptObject(raw []byte) (recoveryObject, error) {
	line := lastObject(raw)
	if len(line) == 0 || len(line) > commandOutputLimit || line[0] != '{' {
		return nil, fail("control_response_invalid")
	}
	return recoveryJSON(line)
}

func activeAcceptanceValid(value recoveryObject) bool {
	selected := value["proposal_action"] == "select" && value["active_regime_verified"] == true && value["strategy_eligibility_verified"] == true && value["cash_path_verified"] == false && recoveryHas([]string{"enter", "cash"}, recoveryString(value, "decision_action"))
	cash := value["proposal_action"] == "cash" && value["active_regime_verified"] == false && value["strategy_eligibility_verified"] == false && value["cash_path_verified"] == true && value["decision_action"] == "cash"
	return value["status"] == "passed" && value["execution_scope"] == "isolated_active_selection_and_acceptance" && value["selector_version"] == "2.0.0" && value["regime_spec_version"] == "3.0.0" && (selected || cash) && value["broker_access"] == false && deploymentZero(value["orders_submitted"]) && value["canonical_decision_changed"] == false && value["simulation"] == true && value["live_effect"] == "none"
}

func intradayAcceptanceValid(value recoveryObject) bool {
	return value["status"] == "passed" && value["execution_scope"] == "isolated_intraday_selection_and_acceptance" && recoveryHas([]string{"hold", "flatten"}, recoveryString(value, "decision_action")) && value["broker_access"] == false && deploymentZero(value["orders_submitted"]) && value["canonical_decision_changed"] == false && value["simulation"] == true && value["live_effect"] == "none"
}

func regimeShadowValid(value recoveryObject) bool {
	observation := recoveryMap(value["observation"])
	return recoveryHas([]string{"observed", "not_observed"}, recoveryString(value, "status")) && observation["selector_effect"] == "none" && observation["paper_effect"] == "none" && observation["live_effect"] == "none" && value["transaction_authority"] == false && value["live_effect"] == "none"
}

// rehearsalSource writes a snapshot of the Paper runtime's SQLite for one
// isolated acceptance container; release removes it after the run.
func (c *Controller) rehearsalSource(ctx context.Context) (string, func(), error) {
	source, release, err := canonicalSnapshot(ctx, c.cfg.Root, filepath.Join(c.paperRoot(), "runtime", "runtime.sqlite3"))
	if err != nil {
		return "", nil, fail("paper_rehearsal_source_unavailable")
	}
	return source, release, nil
}

// isolatedRunArguments are the common bounds of an isolated acceptance
// container: no network, read-only root, the Runtime user, no capabilities,
// the snapshot of the Paper runtime mounted read-only as its source.
func (c *Controller) isolatedRunArguments(image, contextHost, source string) []string {
	return []string{"run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--user", "10001:10001",
		"--cap-drop", "ALL", "--security-opt", "no-new-privileges:true", "--pids-limit", "128", "--memory", "512m",
		"--env", "AIQL_IMAGE_DIGEST=" + image, "--env", "AIQL_DAILY_REHEARSAL_ISOLATED=1",
		"--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=128m",
		"--tmpfs", containerWorkspace + "/signals:rw,nosuid,nodev,uid=10001,gid=10001,mode=0700,size=64m",
		"--tmpfs", containerWorkspace + "/automation/agent-paper-inbox:rw,nosuid,nodev,uid=10001,gid=10001,mode=0700,size=32m",
		"--mount", "type=bind,source=" + source + ",target=/run/aiql-source,readonly",
		"--mount", "type=bind,source=" + contextHost + ",target=/run/aiql-context.json,readonly"}
}

// rehearseDecision runs one phase of the zero-order decision rehearsal for the
// Context at contextHost (contextPath is the same file as the Paper container
// sees it). keepOutputs retains the premarket outputs for the paired intraday
// rehearsal of the validation batch under qaID.
func (c *Controller) rehearseDecision(ctx context.Context, phase, contextPath, contextHost, releaseID string, keepOutputs bool, qaID string) (report rehearsalReport, err error) {
	report = rehearsalReport{stage: "setup", mode: "unknown"}
	if phase != "premarket" && phase != "intraday" || !rehearsalReleaseID.MatchString(releaseID) || !rehearsalReleaseID.MatchString(qaID) {
		return report, fail("paper_rehearsal_arguments_invalid")
	}
	paper := c.paperRoot()
	daily := contextIsDaily(contextHost)
	report.stage = "market_roots"
	roots, err := c.readMarketRoots(ctx, contextHost, "", "")
	if err != nil {
		return report, report.failed(report.stage, "", err)
	}
	now := c.now()
	tradingDate, previous := now.Format(time.DateOnly), now.AddDate(0, 0, -1).Format(time.DateOnly)
	diag := marketDiagnostics{phase: phase, day: tradingDate, sourceMode: "historical-rehearsal"}
	qaRoot := filepath.Join(paper, "exports", "agent-paper-inputs", "qa", qaID)
	qaContainer := containerWorkspace + "/exports/agent-paper-inputs/qa/" + qaID
	inputHost := filepath.Join(qaRoot, phase+".input.json")
	outputRoot := filepath.Join(qaRoot, phase+"-output")
	premarketHost := filepath.Join(qaRoot, "premarket-output", "paper-decision.json")
	captureDB, acceptanceDB := containerState+"/runtime.sqlite3", "/run/aiql-source/runtime.sqlite3"
	if phase == "intraday" && keepOutputs && daily {
		premarketHost = filepath.Join(qaRoot, "accepted", "premarket.json")
		captureDB, acceptanceDB = qaContainer+"/accepted/runtime.sqlite3", "/run/aiql-accepted/runtime.sqlite3"
	}
	for _, dir := range []string{qaRoot, outputRoot} {
		if err := ownedDirectory(paper, dir, 0o770, runtimeImageUID, runtimeImageUID); err != nil {
			return report, report.failed(report.stage, "", fail("paper_rehearsal_storage_unavailable"))
		}
	}
	premarketContainer := ""
	if phase == "premarket" {
		mode := "strict"
		if daily {
			mode = "candidate-isolated"
		}
		report.stage = "market_sync"
		if roots, err = c.syncMarketRoots(ctx, roots, previous, mode, diag); err != nil {
			return report, report.failed(report.stage, "", err)
		}
	} else {
		if info, err := os.Lstat(premarketHost); err != nil || !info.Mode().IsRegular() || info.Size() == 0 {
			return report, report.failed(report.stage, "", fail("paper_rehearsal_premarket_missing"))
		}
		relative, _ := filepath.Rel(qaRoot, premarketHost)
		premarketContainer = qaContainer + "/" + filepath.ToSlash(relative)
	}
	bundle := filepath.Join(qaRoot, "market-data-"+phase+".tar.gz")
	_ = os.Remove(bundle)
	defer os.Remove(bundle)
	report.stage = "market_archive"
	archived, bundleSHA, err := archiveMarketRoots(bundle, paper, roots)
	if err != nil {
		return report, report.failed(report.stage, "", err)
	}
	roots = archived
	capture := []string{runtimeEntrypoint, "quant-cloud-runtime", "paper-day", "capture-input", "--environment", "paper", "--db", captureDB, "--repository-root", containerRepository, "--task-context", contextPath, "--phase", phase, "--market-bundle-sha256", bundleSHA, "--operation-log-db", qaContainer + "/capture-trace.sqlite3", "--output", qaContainer + "/" + phase + ".input.json.pending"}
	if phase == "intraday" {
		capture = append(capture, "--decision", premarketContainer)
	}
	if phase == "premarket" && daily && len(roots.failed) > 0 {
		capture = append(capture, "--failed-market-roots", marketRootList(roots.failed))
	}
	_ = os.Remove(inputHost + ".pending")
	report.stage = "capture"
	result, runErr := c.paperExec(ctx, marketCommandTimeout, nil, capture...)
	if runErr != nil || result.ExitCode != 0 {
		return report, report.failed(report.stage, string(result.Stderr)+string(result.Stdout), fail("paper_rehearsal_capture_failed"))
	}
	pending, err := readBounded(inputHost+".pending", 4*1024*1024)
	if err != nil {
		return report, report.failed(report.stage, "", fail("paper_rehearsal_capture_failed"))
	}
	snapshot, err := recoveryJSON(pending)
	marketRootsValue, _ := snapshot["market_roots"].([]any)
	if err != nil || snapshot["cash_only_reason"] == "market_data_unavailable" || len(marketRootsValue) == 0 {
		return report, report.failed(report.stage, "", fail("paper_rehearsal_input_unusable"))
	}
	if err := publishOwned(inputHost+".pending", 0o440, runtimeImageUID, runtimeImageUID); err != nil {
		return report, report.failed(report.stage, "", fail("paper_rehearsal_storage_unavailable"))
	}
	if err := os.Rename(inputHost+".pending", inputHost); err != nil {
		return report, report.failed(report.stage, "", fail("paper_rehearsal_storage_unavailable"))
	}
	_ = os.Remove(bundle)
	// The isolated worker: the model first, the deterministic fallback only for
	// the daily Context. A rehearsal has no systemd invocation, so each attempt
	// owns a fresh cleanup scope.
	invocation := c.cfg.Configuration["INVOCATION_ID"]
	if !controlInvocation(invocation) {
		if invocation, err = capabilityNonce(16); err != nil {
			return report, report.failed("worker", "", err)
		}
	}
	// The daily roster is judged by the Runtime itself; only the
	// single-strategy Trial still runs the Codex worker.
	report.stage, report.mode = "worker", "runtime"
	if !daily {
		report.mode = "codex"
	}
	if _, err := c.runModelAs(ctx, invocation, 8*time.Minute, phase, report.mode, inputHost, outputRoot, premarketHost, contextHost); err != nil {
		// A lost worker may still be writing its output; nothing runs beside it.
		if modelCleanupFailure(err) || c.commandLost || !daily {
			return report, report.failed("worker", "", fail("paper_rehearsal_worker_failed"))
		}
		report.mode = "fallback"
		if _, err := c.runModelAs(ctx, invocation, 8*time.Minute, phase, "fallback", inputHost, outputRoot, premarketHost, contextHost); err != nil {
			return report, report.failed("worker", "", fail("paper_rehearsal_worker_failed"))
		}
	}
	proposalHost := filepath.Join(outputRoot, "paper-decision.json")
	if info, err := os.Lstat(proposalHost); err != nil || !info.Mode().IsRegular() || info.Size() == 0 {
		return report, report.failed("worker", "", fail("paper_rehearsal_proposal_missing"))
	}
	if !daily {
		// Exercise the actual receiving gate on the isolated proposal. Development
		// mode keeps this validation's logs out of the canonical Paper timeline;
		// accept-decision validates only and does not publish to the trading inbox.
		report.stage = "acceptance_runtime"
		handoff := []string{runtimeEntrypoint, "quant-cloud-runtime", "paper-day", "accept-decision", "--environment", "development", "--repository-root", containerRepository, "--task-context", contextPath, "--require-runtime-image", "--input-snapshot", qaContainer + "/" + phase + ".input.json", "--decision", qaContainer + "/" + phase + "-output/paper-decision.json"}
		if phase == "intraday" {
			handoff = append(handoff, "--premarket-decision", premarketContainer)
		}
		result, runErr := c.paperExec(ctx, 170*time.Second, nil, handoff...)
		if runErr != nil || result.ExitCode != 0 {
			return report, report.failed(report.stage, string(result.Stderr)+string(result.Stdout), fail("paper_rehearsal_acceptance_failed"))
		}
		if phase == "intraday" {
			report.stage = "cleanup"
			if err := os.RemoveAll(qaRoot); err != nil {
				return report, report.failed(report.stage, "", fail("paper_rehearsal_cleanup_failed"))
			}
		}
		return report, nil
	}
	// The real isolated worker validates DailyProposal itself. Do not send this
	// rehearsal to acceptance, the trading inbox, Risk, or Broker execution.
	if phase == "premarket" || keepOutputs {
		report.stage = "acceptance_setup"
		image, err := deploymentPointer(c.cfg, "paper")
		if err != nil || image == "" {
			return report, report.failed(report.stage, "", fail("paper_image_unavailable"))
		}
		source, release, err := c.rehearsalSource(ctx)
		if err != nil {
			return report, report.failed(report.stage, "", err)
		}
		defer release()
		run := append(c.isolatedRunArguments(image, contextHost, source),
			"--mount", "type=bind,source="+inputHost+",target=/run/aiql-input.json,readonly",
			"--mount", "type=bind,source="+proposalHost+",target=/run/aiql-proposal.json,readonly")
		state := []string{}
		if keepOutputs {
			if phase == "premarket" {
				run = append(run, "--mount", "type=bind,source="+qaRoot+",target=/run/aiql-qa")
				state = []string{"--output", "/run/aiql-qa/accepted"}
			} else {
				report.stage = "acceptance_database"
				if err := c.prepareReadonlyRehearsalDatabase(qaRoot); err != nil {
					return report, report.failed(report.stage, "", err)
				}
				run = append(run, "--mount", "type=bind,source="+filepath.Join(qaRoot, "accepted")+",target=/run/aiql-accepted,readonly")
				state = []string{"--premarket-decision", "/run/aiql-accepted/premarket.json"}
			}
		}
		report.stage = "acceptance_configuration"
		configuration, err := c.configurationMountArguments()
		if err != nil {
			return report, report.failed(report.stage, "", err)
		}
		run = append(run, configuration...)
		report.stage = "acceptance_market_roots"
		accepted, err := c.readMarketRoots(ctx, contextHost, inputHost, "")
		if err != nil {
			return report, report.failed(report.stage, "", err)
		}
		for _, root := range accepted.roots {
			host := filepath.Join(paper, filepath.FromSlash(root))
			if recoveryHas(accepted.available, root) {
				if info, err := os.Lstat(host); err != nil || !info.IsDir() {
					return report, report.failed(report.stage, "", fail("paper_rehearsal_market_root_missing"))
				}
				run = append(run, "--mount", "type=bind,src="+host+",dst="+containerRepository+"/"+root+",readonly")
			} else {
				run = append(run, "--tmpfs", containerRepository+"/"+root+":ro,noexec,nosuid,nodev,size=1m")
			}
		}
		report.stage = "acceptance_roster"
		roster, err := c.rosterMount(contextHost)
		if err != nil {
			return report, report.failed(report.stage, "", err)
		}
		run = append(run, roster...)
		report.stage = "acceptance_runtime"
		run = append(run, image, runtimeEntrypoint, "quant-cloud-runtime", "paper-day", "rehearse-active-selection", "--environment", "development", "--repository-root", containerRepository, "--db", acceptanceDB, "--task-context", "/run/aiql-context.json", "--input-snapshot", "/run/aiql-input.json", "--proposal", "/run/aiql-proposal.json")
		run = append(run, state...)
		result, runErr := c.runContainerCommand(ctx, Command{Name: "docker", Args: run, Timeout: 15 * time.Minute, ExtraFiles: []*os.File{}})
		if runErr != nil || result.ExitCode != 0 {
			return report, report.failed(report.stage, string(result.Stderr)+string(result.Stdout), fail("paper_rehearsal_acceptance_failed"))
		}
		report.stage = "acceptance_receipt"
		acceptance, err := receiptObject(result.Stdout)
		if err != nil {
			return report, report.failed(report.stage, "", fail("paper_rehearsal_acceptance_invalid"))
		}
		if phase == "intraday" {
			if !intradayAcceptanceValid(acceptance) {
				return report, report.failed(report.stage, "", fail("paper_rehearsal_acceptance_invalid"))
			}
			report.accepted = acceptance
		} else {
			if !activeAcceptanceValid(acceptance) {
				return report, report.failed(report.stage, "", fail("paper_rehearsal_acceptance_invalid"))
			}
			report.active = acceptance
			report.stage = "regime_shadow"
			shadowResult, runErr := c.paperExec(ctx, 170*time.Second, nil, runtimeEntrypoint, "quant-cloud-runtime", "paper-day", "regime-shadow", "--environment", "development", "--repository-root", containerRepository, "--trading-date", tradingDate, "--proposal", qaContainer+"/"+phase+"-output/paper-decision.json")
			if runErr != nil || shadowResult.ExitCode != 0 {
				return report, report.failed(report.stage, string(shadowResult.Stderr)+string(shadowResult.Stdout), fail("paper_rehearsal_regime_shadow_failed"))
			}
			shadow, err := receiptObject(shadowResult.Stdout)
			if err != nil || !regimeShadowValid(shadow) {
				return report, report.failed(report.stage, "", fail("paper_rehearsal_regime_shadow_invalid"))
			}
			report.regime = shadow
		}
	}
	report.stage = "cleanup"
	if !keepOutputs || phase == "intraday" {
		if err := os.RemoveAll(qaRoot); err != nil {
			return report, report.failed(report.stage, "", fail("paper_rehearsal_cleanup_failed"))
		}
	}
	return report, nil
}

// prepareReadonlyRehearsalDatabase closes the WAL of the disposable QA database
// the premarket rehearsal accepted into, so the intraday acceptance can read it
// from a read-only mount. Only this nonce-bound QA database changes journal
// format; the canonical SQLite is never touched and a busy writer stops it.
func (c *Controller) prepareReadonlyRehearsalDatabase(qaRoot string) error {
	base := filepath.Join(c.paperRoot(), "exports", "agent-paper-inputs", "qa")
	if filepath.Dir(filepath.Clean(qaRoot)) != base || !validationQARoot.MatchString(filepath.Base(qaRoot)) {
		return fail("paper_rehearsal_database_path_invalid")
	}
	database := filepath.Join(qaRoot, "accepted", "runtime.sqlite3")
	for _, path := range []string{qaRoot, filepath.Dir(database)} {
		info, err := os.Lstat(path)
		if err != nil || !info.IsDir() {
			return fail("paper_rehearsal_database_path_invalid")
		}
	}
	if info, err := os.Lstat(database); err != nil || !info.Mode().IsRegular() {
		return fail("paper_rehearsal_database_path_invalid")
	}
	db, err := sql.Open("sqlite", "file:"+database+"?mode=rw&_time_format=sqlite&_pragma=busy_timeout(2000)")
	if err != nil {
		return fail("paper_rehearsal_database_unavailable")
	}
	defer db.Close()
	var busy, logged, checkpointed int
	if err := db.QueryRow("PRAGMA wal_checkpoint(TRUNCATE)").Scan(&busy, &logged, &checkpointed); err != nil || busy != 0 || logged != checkpointed {
		return fail("paper_rehearsal_database_busy")
	}
	var mode string
	if err := db.QueryRow("PRAGMA journal_mode=DELETE").Scan(&mode); err != nil || mode != "delete" {
		return fail("paper_rehearsal_database_busy")
	}
	if err := db.Close(); err != nil {
		return fail("paper_rehearsal_database_unavailable")
	}
	for _, suffix := range []string{"-wal", "-shm"} {
		if _, err := os.Lstat(database + suffix); err == nil {
			return fail("paper_rehearsal_database_busy")
		}
	}
	return nil
}

// rehearseOffsession replays the daily selection for a past trading date in
// an isolated container with no network, no Broker and no canonical write;
// the Runtime's own receipt must say so.
func (c *Controller) rehearseOffsession(ctx context.Context, contextHost, releaseID, tradingDate string) (recoveryObject, error) {
	if !rehearsalReleaseID.MatchString(releaseID) || !recoveryDate.MatchString(tradingDate) {
		return nil, fail("paper_rehearsal_arguments_invalid")
	}
	image, err := deploymentPointer(c.cfg, "paper")
	if err != nil || image == "" {
		return nil, fail("paper_image_unavailable")
	}
	roots, err := c.readMarketRoots(ctx, contextHost, "", "")
	if err != nil {
		return nil, err
	}
	source, release, err := c.rehearsalSource(ctx)
	if err != nil {
		return nil, err
	}
	defer release()
	run := c.isolatedRunArguments(image, contextHost, source)
	configuration, err := c.configurationMountArguments()
	if err != nil {
		return nil, err
	}
	run = append(run, configuration...)
	for _, root := range roots.roots {
		host := filepath.Join(c.paperRoot(), filepath.FromSlash(root))
		if info, err := os.Lstat(host); err == nil && info.IsDir() {
			run = append(run, "--mount", "type=bind,src="+host+",dst="+containerRepository+"/"+root+",readonly")
		}
	}
	roster, err := c.rosterMount(contextHost)
	if err != nil {
		return nil, err
	}
	run = append(run, roster...)
	run = append(run, image, runtimeEntrypoint, "quant-cloud-runtime", "paper-day", "rehearse-offsession-selection", "--environment", "development", "--repository-root", containerRepository, "--db", "/run/aiql-source/runtime.sqlite3", "--task-context", "/run/aiql-context.json", "--trading-date", tradingDate)
	result, runErr := c.runContainerCommand(ctx, Command{Name: "docker", Args: run, Timeout: 15 * time.Minute, ExtraFiles: []*os.File{}})
	if runErr != nil || result.ExitCode != 0 {
		return nil, fail("paper_offsession_rehearsal_failed")
	}
	value, err := receiptObject(result.Stdout)
	if err != nil {
		return nil, fail("paper_offsession_rehearsal_invalid")
	}
	if _, err := deploymentOffsessionEvidence(recoveryCanonical(value)); err != nil {
		return nil, fail("paper_offsession_rehearsal_invalid")
	}
	// The receipt must anchor its replay to the day this rehearsal asked for.
	if recoveryString(value, "replay_anchor") != tradingDate {
		return nil, fail("paper_offsession_rehearsal_invalid")
	}
	return value, nil
}
