package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/cloudruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

var runtimeNow = time.Now

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }

// loadPaperDayPlan uses the installed daily plan as the default.  A caller can
// only obtain the separate Trial plan by presenting a currently valid,
// exact-image Trial Context; an arbitrary CLI flag cannot select it.
func loadPaperDayPlan(repositoryRoot, taskContextPath, runningImageDigest string, now time.Time) (paperday.Plan, string, error) {
	if taskContextPath == "" {
		profile, err := paperday.LoadDefaultExecutionProfile(repositoryRoot)
		return profile.Plan(), profile.PlanSHA256(), err
	}
	contextValue, _, err := agentpaper.LoadExecutionContext(taskContextPath, repositoryRoot, runningImageDigest, now)
	if err != nil {
		return paperday.Plan{}, "", err
	}
	profile, err := paperday.LoadExecutionProfile(repositoryRoot, contextValue)
	return profile.Plan(), profile.PlanSHA256(), err
}

func run(arguments []string, stdout, stderr io.Writer) int {
	return runWithInput(arguments, os.Stdin, stdout, stderr)
}

func runWithInput(arguments []string, stdin io.Reader, stdout, stderr io.Writer) (exitCode int) {
	if len(arguments) > 0 && arguments[0] == "paper-control" {
		return runPaperControl(arguments[1:], stdin, stdout, stderr)
	}
	if len(arguments) > 0 && arguments[0] == "read-api" {
		return runReadAPI(arguments[1:], stderr)
	}
	if len(arguments) == 0 {
		fmt.Fprintln(stderr, "usage: quant-cloud-runtime serve|check|paper-day <action>|paper-portfolio <action>")
		return 2
	}
	command := arguments[0]
	dispatchCommand := command
	if command == "paper-day" {
		if len(arguments) < 2 {
			fmt.Fprintln(stderr, "Paper day action is required")
			return 2
		}
		actions := map[string]bool{
			"plan": true, "propose": true, "capture-input": true, "validate-input": true,
			"validate-proposal": true, "accept-decision": true, "notification": true,
			"selection-source": true, "restore-decision": true, "market-roots": true, "accept-selection": true, "ensure-decision": true, "selector-config": true,
			"roster-preview": true, "roster-check": true, "rehearse-selection": true, "rehearse-active-selection": true, "rehearse-offsession-selection": true, "regime-shadow": true,
			"status": true, "timeline": true, "trade-report": true, "replay-entry": true, "rehearse-control": true, "activate": true, "session": true, "eod-safety": true,
		}
		dispatchCommand = arguments[1]
		if !actions[dispatchCommand] {
			fmt.Fprintln(stderr, "Paper day action is invalid")
			return 2
		}
		arguments = append([]string{command}, arguments[2:]...)
	} else if command == "paper-portfolio" {
		actions := map[string]bool{"exchange-date": true, "rehearse-open": true, "open": true, "open-daily": true, "recover": true, "reconcile": true, "poll-risk": true, "close-day": true, "close-all": true, "flat-proof": true, "ledger": true, "ledger-program": true, "close-session": true, "status": true, "observe-night-session": true, "invalidate-review-source": true, "daily-review": true, "shadow-ledger": true, "resume-strategy": true, "record-night-diagnostic": true}
		if len(arguments) < 2 || !actions[arguments[1]] {
			fmt.Fprintln(stderr, "Paper portfolio action is invalid")
			return 2
		}
		dispatchCommand = arguments[1]
		if dispatchCommand == "status" {
			dispatchCommand = "portfolio-status"
		}
		arguments = append([]string{command}, arguments[2:]...)
	} else if command != "serve" && command != "check" {
		fmt.Fprintln(stderr, "command must be serve, check, paper-day, or paper-portfolio")
		return 2
	}
	flags := flag.NewFlagSet(command, flag.ContinueOnError)
	flags.SetOutput(stderr)
	environment := flags.String("environment", "", "development, paper, or live")
	dbPath := flags.String("db", "", "canonical SQLite path")
	healthPath := flags.String("health", "/run/aiql/health.json", "ephemeral health path")
	initializeIfMissing := flags.Bool("initialize-if-missing", false, "create canonical SQLite on explicit first boot")
	repositoryRoot := flags.String("repository-root", "", "repository root for immutable bindings")
	decisionPath := flags.String("decision", "", "Agent Paper decision JSON")
	proposalPath := flags.String("proposal", "", "daily manual/AI selection proposal JSON")
	premarketDecisionPath := flags.String("premarket-decision", "", "same-day premarket Agent Paper decision JSON")
	inputSnapshotPath := flags.String("input-snapshot", "", "sanitized Agent Paper input snapshot JSON")
	requireRuntimeImage := flags.Bool("require-runtime-image", false, "require the running Runtime image to match the input snapshot")
	failureTriggered := flags.Bool("failure-triggered", false, "run risk-reducing safety after a failed Paper session")
	taskContextPath := flags.String("task-context", "", "active Agent Paper Runtime Context JSON")
	installContextPath := flags.String("install-context", "", "canonical installed Agent Paper Runtime Context JSON")
	intradayDecisionPath := flags.String("intraday-decision", "", "same-day intraday Agent decision JSON")
	intradayInputSnapshotPath := flags.String("intraday-input-snapshot", "", "same-day intraday Agent input snapshot JSON")
	phaseValue := flags.String("phase", "", "Agent Paper phase")
	outputPath := flags.String("output", "", "immutable output path")
	marketBundleSHA := flags.String("market-bundle-sha256", "", "sanitized market bundle SHA-256")
	preserveBrokerContext := flags.Bool("preserve-broker-context", false, "preserve the active daily Broker context for the running Paper session")
	cashOnlyReason := flags.String("cash-only-reason", "", "market_data_unavailable for a bounded no-entry daily input")
	failedMarketRoots := flags.String("failed-market-roots", "", "comma-separated failed frozen market roots; daily premarket capture only")
	proposalMode := flags.String("proposal-mode", "", "runtime, codex or fallback")
	fallbackReason := flags.String("fallback-reason", "", "bounded reason for a deterministic fallback")
	selectionMode := flags.String("selection-mode", "", "manual or ai daily strategy selection")
	selectionStrategy := flags.String("strategy-id", "", "manual daily strategy ID")
	selectionVersion := flags.String("strategy-version", "", "manual daily strategy version")
	selectorFile := flags.String("selector-file", "", "staged selector data JSON")
	hostSnapshotPath := flags.String("host-snapshot", "", "fresh systemd Host snapshot JSON")
	notificationOperation := flags.String("notification-operation", "", "check or mark one Paper day notification")
	notificationComponent := flags.String("notification-component", "", "Paper day notification component")
	notificationStatus := flags.String("notification-status", "", "Paper day notification status")
	operationLogPath := flags.String("operation-log-db", "", "passive Paper/Live operation log SQLite path")
	readAPISocket := flags.String("read-api-socket", "", "serve only: Unix socket for the Dashboard read API (Paper)")
	tradingDateValue := flags.String("trading-date", "", "Paper/Live operation trading date")
	operationMode := flags.String("mode", "paper", "paper, live, or replay operation log mode")
	pageOffset := flags.Int("page-offset", 0, "append-only timeline event offset from the previous page")
	replayID := flags.String("replay-id", "", "isolated Agent Paper Simulation replay ID")
	confirmSimulation := flags.Bool("confirm-simulation", false, "confirm Simulation-only replay with forced reconciliation")
	portfolioSignalPath := flags.String("portfolio-signal", "", "versioned portfolio strategy signal JSON")
	portfolioSelectionContext := flags.String("selection-context", "", "active daily strategy selection Context JSON")
	portfolioSession := flags.String("session", "", "portfolio trading session: day or night")
	portfolioCloseReason := flags.String("close-reason", "", "strategy_exit, session_end, or safety_flatten")
	portfolioResultSHA := flags.String("result-sha256", "", "SHA-256 of a successful session result")
	portfolioSourceEventHash := flags.String("source-event-hash", "", "canonical event hash to invalidate for research review")
	portfolioCorrectionReason := flags.String("correction-reason", "", "bounded research source correction reason")
	if err := flags.Parse(arguments[1:]); err != nil || flags.NArg() != 0 {
		return 2
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	var operationSQLite *operationlog.SQLiteRecorder
	var operationFailure error
	operationRecorder := operationlog.Recorder(operationlog.NewJSONRecorder(stderr))
	logPortfolio := command == "paper-portfolio" && dispatchCommand != "portfolio-status" && dispatchCommand != "flat-proof" && dispatchCommand != "ledger" && dispatchCommand != "ledger-program" && dispatchCommand != "exchange-date" && dispatchCommand != "rehearse-open" && dispatchCommand != "record-night-diagnostic" && dispatchCommand != "shadow-ledger" && dispatchCommand != "resume-strategy"
	if (command == "paper-day" && dispatchCommand != "timeline" || logPortfolio) && *environment == cloudruntime.EnvironmentPaper {
		path := *operationLogPath
		if path == "" {
			path = os.Getenv("AIQL_OPERATION_LOG_DB")
		}
		if path == "" && *dbPath != "" {
			path = filepath.Join(filepath.Dir(*dbPath), "operation-log.sqlite3")
		}
		operationSQLite = operationlog.OpenBestEffort(path)
		operationRecorder = operationlog.Fanout(operationRecorder, operationSQLite)
		at := runtimeNow().In(paperday.Taipei())
		operationTradingDate := at.Format(time.DateOnly)
		logMode := "paper"
		if dispatchCommand == "replay-entry" {
			logMode = "replay"
		}
		cycleID := "paper-day-" + at.Format("20060102")
		stagePrefix := "paper-day."
		if logPortfolio {
			stagePrefix = "paper-portfolio."
			day := *tradingDateValue
			if day == "" && *portfolioSignalPath != "" {
				if raw, readErr := os.ReadFile(*portfolioSignalPath); readErr == nil {
					var identity struct {
						TradingDate string `json:"trading_date"`
					}
					if json.Unmarshal(raw, &identity) == nil {
						day = identity.TradingDate
					}
				}
			}
			if parsed, parseErr := time.Parse(time.DateOnly, day); parseErr == nil && parsed.Format(time.DateOnly) == day {
				cycleID = "agent-paper-" + strings.ReplaceAll(day, "-", "")
				operationTradingDate = day
			}
		}
		if logMode == "replay" && *replayID != "" {
			cycleID = *replayID
		}
		operationRecorder.Record(operationlog.Event{Mode: logMode, TradingDate: operationTradingDate, CycleID: cycleID, Component: "runtime", Stage: stagePrefix + dispatchCommand, Status: "started", OccurredAt: at, Replay: logMode == "replay"})
		if operationSQLite != nil {
			defer func() {
				closeCtx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
				defer cancel()
				_ = operationSQLite.Close(closeCtx)
			}()
		}
		defer func() {
			status, code := "succeeded", ""
			if exitCode != 0 {
				status, code = "failed", "action_failed"
			}
			operationRecorder.Record(operationlog.Event{Mode: logMode, TradingDate: operationTradingDate, CycleID: cycleID, Component: "runtime", Stage: stagePrefix + dispatchCommand, Status: status, ErrorCode: code, OccurredAt: runtimeNow().In(paperday.Taipei()), Replay: logMode == "replay", Details: operationResultDetails(exitCode, operationFailure)})
		}()
	}

	switch dispatchCommand {

	case "record-night-diagnostic":
		if command != "paper-portfolio" || *environment != cloudruntime.EnvironmentPaper || *operationLogPath == "" || *dbPath != "" || *initializeIfMissing {
			fmt.Fprintln(stderr, "Paper night diagnostic configuration is invalid")
			return 2
		}
		result, err := recordNightDiagnostic(ctx, stdin, *operationLogPath)
		if err != nil {
			fmt.Fprintln(stderr, "Paper night diagnostic could not be recorded")
			return 1
		}
		return encode(stdout, stderr, result)

	case "regime-shadow":
		if *repositoryRoot == "" || *tradingDateValue == "" || *environment != cloudruntime.EnvironmentDevelopment && *environment != cloudruntime.EnvironmentPaper || *environment == cloudruntime.EnvironmentPaper && *dbPath == "" {
			fmt.Fprintln(stderr, "Regime shadow rehearsal configuration is incomplete")
			return 2
		}
		var activeRegime *papercontract.MarketRegime
		var proposalBytes []byte
		if *proposalPath != "" {
			proposal, raw, err := agentpaper.LoadDailyProposal(*proposalPath)
			if err != nil || proposal.TradingDate != *tradingDateValue || proposal.Phase != agentpaper.PhasePremarket {
				fmt.Fprintln(stderr, "Regime shadow proposal is invalid")
				return 2
			}
			activeRegime, proposalBytes = proposal.Regime, raw
		}
		var shadow paperday.RegimeShadowObservation
		canonicalReplay := false
		if *environment == cloudruntime.EnvironmentPaper {
			store, openErr := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: *dbPath})
			if openErr != nil {
				fmt.Fprintln(stderr, "Regime shadow canonical SQLite is unavailable")
				return 1
			}
			if *proposalPath == "" {
				accepted, found, readErr := store.AcceptedDailyDecision(ctx, *tradingDateValue, agentpaper.PhasePremarket)
				var proposal agentpaper.DailyProposal
				decoder := json.NewDecoder(bytes.NewReader(accepted.ProposalBytes))
				decoder.DisallowUnknownFields()
				var trailing any
				if readErr != nil || !found || len(accepted.ProposalBytes) == 0 || len(accepted.ProposalBytes) > 32*1024 || decoder.Decode(&proposal) != nil || decoder.Decode(&trailing) != io.EOF || proposal.SchemaVersion != 1 || proposal.TradingDate != *tradingDateValue || proposal.Phase != agentpaper.PhasePremarket {
					_ = store.Close()
					fmt.Fprintln(stderr, "Regime shadow accepted premarket proposal is unavailable or invalid")
					return 1
				}
				// Keep the canonical bytes; re-encoding would change the proposal
				// hash used by DailyRegimeShadow/RecordDailyRegimeShadow.
				activeRegime, proposalBytes = proposal.Regime, accepted.ProposalBytes
			}
			canonicalObservation, found, readErr := store.DailyRegimeShadow(ctx, *tradingDateValue, proposalBytes)
			openErr = readErr
			canonicalReplay = found
			if openErr == nil && canonicalReplay {
				canonicalBytes, marshalErr := json.Marshal(canonicalObservation)
				if marshalErr != nil || json.Unmarshal(canonicalBytes, &shadow) != nil {
					openErr = opsruntime.ErrConflict
				}
			}
			if openErr == nil && !canonicalReplay {
				shadowContext, cancelShadow := context.WithTimeout(ctx, 15*time.Second)
				shadow = paperday.ObserveRegimeShadow(shadowContext, *repositoryRoot, *tradingDateValue, activeRegime, nil)
				cancelShadow()
				observationBytes, marshalErr := json.Marshal(shadow)
				if marshalErr != nil {
					_ = store.Close()
					fmt.Fprintln(stderr, "Regime shadow could not be encoded")
					return 1
				}
				canonicalReplay, openErr = store.RecordDailyRegimeShadow(ctx, *tradingDateValue, proposalBytes, observationBytes, runtimeNow())
			}
			_ = store.Close()
			if openErr != nil {
				fmt.Fprintln(stderr, "Regime shadow was not bound to the accepted premarket proposal")
				return 1
			}
			status := "skipped"
			if shadow.Status == "observed" {
				status = "succeeded"
			}
			details := shadow.Details()
			details["canonical_replay"] = canonicalReplay
			operationRecorder.Record(operationlog.Event{Mode: "paper", TradingDate: *tradingDateValue, CycleID: "agent-paper-" + strings.ReplaceAll(*tradingDateValue, "-", ""), Component: "market", Stage: "market.regime-shadow", Status: status, OccurredAt: runtimeNow().In(paperday.Taipei()), Details: details})
		} else {
			shadowContext, cancelShadow := context.WithTimeout(ctx, 15*time.Second)
			shadow = paperday.ObserveRegimeShadow(shadowContext, *repositoryRoot, *tradingDateValue, activeRegime, nil)
			cancelShadow()
		}
		return encode(stdout, stderr, map[string]any{"status": shadow.Status, "observation": shadow, "canonical_replay": canonicalReplay, "transaction_authority": false, "live_effect": "none"})

	case "exchange-date":
		if command != "paper-portfolio" || *repositoryRoot == "" || *portfolioSession == "" {
			fmt.Fprintln(stderr, "portfolio exchange-date configuration is incomplete")
			return 2
		}
		result, err := portfolioExchangeDate(*repositoryRoot, *portfolioSession, runtimeNow())
		if err != nil {
			fmt.Fprintln(stderr, "portfolio exchange-date failed:", err)
			return 1
		}
		return encode(stdout, stderr, result)
	case "rehearse-open":
		if command != "paper-portfolio" || *environment != cloudruntime.EnvironmentDevelopment || *repositoryRoot == "" || *dbPath == "" || *taskContextPath == "" || *portfolioSignalPath == "" {
			fmt.Fprintln(stderr, "portfolio rehearsal configuration is incomplete")
			return 2
		}
		result, err := rehearsePortfolioOpen(ctx, portfolioRehearsalConfig{RepositoryRoot: *repositoryRoot, DBPath: *dbPath, ContextPath: *taskContextPath, SignalPath: *portfolioSignalPath, InitializeIfMissing: *initializeIfMissing, Now: runtimeNow})
		if err != nil {
			fmt.Fprintln(stderr, "portfolio rehearsal failed:", err)
			return 1
		}
		return encode(stdout, stderr, result)
	case "open":
		if command != "paper-portfolio" || *environment != cloudruntime.EnvironmentPaper || *repositoryRoot == "" || *dbPath == "" || *taskContextPath == "" || *portfolioSignalPath == "" || *initializeIfMissing {
			fmt.Fprintln(stderr, "active portfolio open configuration is incomplete")
			return 2
		}
		result, err := openPortfolio(ctx, portfolioActiveConfig{RepositoryRoot: *repositoryRoot, DBPath: *dbPath, ProgramContextPath: *taskContextPath, SignalPath: *portfolioSignalPath, Now: runtimeNow, OperationLog: operationRecorder})
		if err != nil {
			operationFailure = err
			fmt.Fprintln(stderr, "portfolio open failed:", err)
			writeNotSubmittedTerminal(stdout, err)
			return 1
		}
		return encode(stdout, stderr, result)
	case "open-daily":
		if command != "paper-portfolio" || *environment != cloudruntime.EnvironmentPaper || *repositoryRoot == "" || *dbPath == "" || *taskContextPath == "" || *portfolioSelectionContext == "" || *tradingDateValue == "" || *initializeIfMissing {
			fmt.Fprintln(stderr, "active daily portfolio open configuration is incomplete")
			return 2
		}
		result, err := openDailyPortfolio(ctx, portfolioActiveConfig{RepositoryRoot: *repositoryRoot, DBPath: *dbPath, ProgramContextPath: *taskContextPath, SelectionContextPath: *portfolioSelectionContext, TradingDate: *tradingDateValue, Now: runtimeNow, OperationLog: operationRecorder})
		if err != nil {
			operationFailure = err
			fmt.Fprintln(stderr, "daily portfolio open failed:", err)
			writeNotSubmittedTerminal(stdout, err)
			return 1
		}
		return encode(stdout, stderr, result)
	case "ledger":
		// The Host repair reads the stored ledger here instead of opening the
		// Runtime file. It needs only the store: no Program, image binding or
		// expiry, so a rollback or recovery across images can always read it.
		if command != "paper-portfolio" || *environment != cloudruntime.EnvironmentPaper || *dbPath == "" || *initializeIfMissing {
			return 2
		}
		result, err := portfolioLedgerRead(ctx, *dbPath)
		if err != nil {
			operationFailure = err
			fmt.Fprintln(stderr, "Portfolio ledger unavailable")
			return 1
		}
		return encode(stdout, stderr, result)
	case "ledger-program":
		if command != "paper-portfolio" || *environment != cloudruntime.EnvironmentPaper || *repositoryRoot == "" || *dbPath == "" || *taskContextPath != "" || *initializeIfMissing {
			return 2
		}
		result, err := portfolioLedgerProgram(ctx, *repositoryRoot, *dbPath, runtimeNow)
		if err != nil {
			operationFailure = err
			fmt.Fprintln(stderr, "Portfolio ledger program unavailable")
			return 1
		}
		return encode(stdout, stderr, result)
	case "flat-proof":
		if command != "paper-portfolio" || *environment != cloudruntime.EnvironmentPaper || *dbPath == "" || *initializeIfMissing {
			return 2
		}
		result, err := portfolioFlatProof(ctx, *dbPath)
		if err != nil {
			operationFailure = err
			fmt.Fprintln(stderr, "Portfolio flat proof unavailable")
			return 1
		}
		return encode(stdout, stderr, result)
	case "recover", "reconcile", "poll-risk", "close-day", "close-all", "close-session", "portfolio-status":
		if command != "paper-portfolio" || *environment != cloudruntime.EnvironmentPaper || *repositoryRoot == "" || *dbPath == "" || *taskContextPath == "" || *initializeIfMissing {
			fmt.Fprintln(stderr, "active portfolio configuration is incomplete")
			return 2
		}
		config := portfolioActiveConfig{RepositoryRoot: *repositoryRoot, DBPath: *dbPath, ProgramContextPath: *taskContextPath, TradingDate: *tradingDateValue, Session: *portfolioSession, CloseReason: *portfolioCloseReason, Now: runtimeNow, OperationLog: operationRecorder}
		var result map[string]any
		var err error
		switch dispatchCommand {
		case "recover":
			result, err = recoverPortfolio(ctx, config)
		case "reconcile":
			result, err = reconcilePortfolio(ctx, config)
		case "poll-risk":
			result, err = pollPortfolioRisk(ctx, config)
		case "close-day":
			result, err = closePortfolioDay(ctx, config)
		case "close-all":
			result, err = closePortfolioAll(ctx, config)
		case "close-session":
			result, err = closePortfolioSession(ctx, config)
		case "portfolio-status":
			result, err = portfolioStatus(ctx, config)
		}
		if err != nil {
			operationFailure = err
			fmt.Fprintln(stderr, "portfolio "+dispatchCommand+" failed:", err)
			return 1
		}
		return encode(stdout, stderr, result)

	case "rehearse-selection":
		if *environment != cloudruntime.EnvironmentDevelopment || *repositoryRoot == "" || *dbPath == "" || *taskContextPath == "" || *proposalPath == "" {
			fmt.Fprintln(stderr, "isolated daily selection rehearsal configuration is incomplete")
			return 2
		}
		result, err := rehearseDailySelection(ctx, *repositoryRoot, *dbPath, *taskContextPath, *proposalPath)
		if err != nil {
			fmt.Fprintln(stderr, "daily selection rehearsal failed:", err)
			return 1
		}
		return encode(stdout, stderr, result)
	case "rehearse-active-selection":
		if *environment != cloudruntime.EnvironmentDevelopment || *repositoryRoot == "" || *dbPath == "" || *taskContextPath == "" || *inputSnapshotPath == "" || *proposalPath == "" {
			fmt.Fprintln(stderr, "isolated active daily selection rehearsal configuration is incomplete")
			return 2
		}
		result, err := rehearseActiveDailySelectionWithState(ctx, *repositoryRoot, *dbPath, *taskContextPath, *inputSnapshotPath, *proposalPath, *outputPath, *premarketDecisionPath)
		if err != nil {
			fmt.Fprintln(stderr, "active daily selection rehearsal failed:", err)
			return 1
		}
		return encode(stdout, stderr, result)
	case "rehearse-offsession-selection":
		if *environment != cloudruntime.EnvironmentDevelopment || *repositoryRoot == "" || *dbPath == "" || *taskContextPath == "" || *tradingDateValue == "" {
			fmt.Fprintln(stderr, "isolated off-session daily selection rehearsal configuration is incomplete")
			return 2
		}
		result, err := rehearseOffsessionDailySelection(ctx, *repositoryRoot, *dbPath, *taskContextPath, *tradingDateValue)
		if err != nil {
			fmt.Fprintln(stderr, "off-session daily selection rehearsal failed:", err)
			return 1
		}
		return encode(stdout, stderr, result)
	case "roster-preview":
		if *repositoryRoot == "" || *dbPath == "" {
			return 2
		}
		roster, rejected, err := previewDailyRoster(ctx, *repositoryRoot, *dbPath, *tradingDateValue)
		if err != nil {
			fmt.Fprintln(stderr, err)
			return 1
		}
		return encode(stdout, stderr, map[string]any{"status": "observed", "roster": roster, "rejected": rejected, "read_only": true, "live_effect": "none"})
	case "roster-check":
		execution, _, err := agentpaper.LoadControlRehearsalContext(*taskContextPath, *repositoryRoot, os.Getenv("AIQL_IMAGE_DIGEST"), runtimeNow())
		if err != nil || !execution.IsDailySelection() {
			fmt.Fprintln(stderr, "daily Context is invalid")
			return 1
		}
		store, err := opsruntime.OpenReadOnly(ctx, *dbPath)
		if err != nil {
			fmt.Fprintln(stderr, err)
			return 1
		}
		defer store.Close()
		for _, profile := range execution.DailyStrategies() {
			if err = store.VerifyDailyStrategyEligibility(ctx, *repositoryRoot, profile, *tradingDateValue); err != nil {
				fmt.Fprintln(stderr, err)
				return 1
			}
		}
		return encode(stdout, stderr, map[string]any{"status": "verified", "strategy_count": len(execution.DailyStrategies()), "live_effect": "none"})
	case "selector-config":
		if *selectorFile == "" || *dbPath == "" || filepath.Clean(filepath.Dir(*selectorFile)) != filepath.Clean(filepath.Dir(*dbPath)) {
			fmt.Fprintln(stderr, "selector data must use the canonical staging directory")
			return 2
		}
		raw, err := os.ReadFile(*selectorFile)
		if err != nil {
			fmt.Fprintln(stderr, err)
			return 1
		}
		config, sha, err := paperday.DecodeSelectorConfig(raw)
		if err != nil {
			fmt.Fprintln(stderr, err)
			return 1
		}
		return encode(stdout, stderr, map[string]any{"status": "validated", "version": config.Version, "model": config.Model, "sha256": sha, "live_effect": "none"})
	case "ensure-decision":
		if *environment != cloudruntime.EnvironmentPaper || *dbPath == "" {
			fmt.Fprintln(stderr, "canonical Paper environment is required")
			return 2
		}
		if err := ensureDailyDecision(ctx, *repositoryRoot, *dbPath, *taskContextPath, runtimeNow); err != nil {
			fmt.Fprintln(stderr, "daily decision unavailable:", err)
			return 1
		}
		return encode(stdout, stderr, map[string]any{"status": "daily_decision_available", "live_effect": "none"})
	case "selection-source", "restore-decision", "market-roots":
		if *repositoryRoot == "" || *taskContextPath == "" {
			fmt.Fprintln(stderr, "daily selection Context is required")
			return 2
		}
		execution, contextSHA, err := agentpaper.LoadExecutionContext(*taskContextPath, *repositoryRoot, os.Getenv("AIQL_IMAGE_DIGEST"), runtimeNow())
		if err != nil {
			fmt.Fprintln(stderr, "daily selection Context is invalid")
			return 1
		}
		if dispatchCommand == "market-roots" {
			available := execution.MarketEvidenceRoots()
			if *inputSnapshotPath != "" {
				snapshot, _, loadErr := agentpaper.LoadInputSnapshot(*inputSnapshotPath)
				if loadErr != nil || snapshot.TaskContextSHA256 != contextSHA || snapshot.OperationalReleaseID != execution.ReleaseID() ||
					agentpaper.ValidateInputRuntime(snapshot, os.Getenv("AIQL_IMAGE_DIGEST")) != nil ||
					agentpaper.ValidateInputSnapshotForContext(*repositoryRoot, snapshot, execution, runtimeNow()) != nil {
					fmt.Fprintln(stderr, "market input binding is invalid")
					return 1
				}
				available = []string{}
				for _, root := range snapshot.MarketRoots {
					available = append(available, root.Path)
				}
			} else if agentpaper.Phase(*phaseValue) == agentpaper.PhaseIntraday {
				if *environment != cloudruntime.EnvironmentPaper || *dbPath == "" || !execution.IsDailySelection() {
					fmt.Fprintln(stderr, "canonical intraday input source is required")
					return 2
				}
				store, openErr := opsruntime.OpenReadOnly(ctx, *dbPath)
				if openErr != nil {
					fmt.Fprintln(stderr, "canonical intraday input source is unavailable")
					return 1
				}
				defer store.Close()
				snapshot, loadErr := agentpaperexecution.AcceptedPremarketInput(ctx, store, agentpaperexecution.AgentInputConfig{PremarketDecision: *decisionPath, RunningImageDigest: os.Getenv("AIQL_IMAGE_DIGEST")}, runtimeNow().In(paperday.Taipei()).Format(time.DateOnly), contextSHA)
				if loadErr != nil || snapshot.OperationalReleaseID != execution.ReleaseID() || agentpaper.ValidateInputSnapshotForContext(*repositoryRoot, snapshot, execution, snapshot.IssuedAt) != nil {
					fmt.Fprintln(stderr, "canonical premarket data binding is invalid")
					return 1
				}
				available = []string{}
				for _, root := range snapshot.MarketRoots {
					available = append(available, root.Path)
				}
			}
			return encode(stdout, stderr, map[string]any{"market_roots": execution.MarketEvidenceRoots(), "available_market_roots": available, "daily_selection": execution.IsDailySelection()})
		}
		if *environment != cloudruntime.EnvironmentPaper || *dbPath == "" {
			fmt.Fprintln(stderr, "canonical Paper environment and database are required")
			return 2
		}
		if dispatchCommand == "restore-decision" {
			restored, restoreErr := restoreDailyDecision(ctx, *repositoryRoot, *dbPath, *tradingDateValue, agentpaper.Phase(*phaseValue), execution, contextSHA)
			if restoreErr != nil {
				fmt.Fprintln(stderr, "daily decision restoration failed:", restoreErr)
				return 1
			}
			return encode(stdout, stderr, map[string]any{"status": "observed", "restored": restored, "live_effect": "none"})
		}
		if !execution.IsDailySelection() {
			fmt.Fprintln(stderr, "this Context has no daily selection interface")
			return 1
		}
		store, openErr := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: *dbPath})
		if openErr != nil {
			fmt.Fprintln(stderr, openErr)
			return 1
		}
		defer store.Close()
		replayed, sourceErr := store.RequestDailySelection(ctx, execution.ReleaseID(), *tradingDateValue, agentpaper.DailySelectionSource{Mode: *selectionMode, StrategyID: *selectionStrategy, StrategyVersion: *selectionVersion}, execution.DailyStrategies(), runtimeNow())
		if sourceErr != nil {
			fmt.Fprintln(stderr, "daily selection source rejected:", sourceErr)
			return 1
		}
		return encode(stdout, stderr, map[string]any{"status": "selection_requested", "trading_date": *tradingDateValue, "idempotent_replay": replayed, "live_effect": "none"})
	case "plan":
		if *phaseValue == "trial-timer-specs" {
			plan, planSHA, err := paperday.LoadTrial(*repositoryRoot)
			if err != nil {
				fmt.Fprintln(stderr, "Paper day trial timer plan is invalid")
				return 1
			}
			timers, timerErr := plan.Timers()
			if timerErr != nil {
				fmt.Fprintln(stderr, "Paper day trial timer plan is invalid")
				return 1
			}
			return encode(stdout, stderr, map[string]any{"status": "planned", "timers": timers, "plan_sha256": planSHA, "simulation": true, "live_effect": "none"})
		}
		plan, planSHA, err := loadPaperDayPlan(*repositoryRoot, *taskContextPath, os.Getenv("AIQL_IMAGE_DIGEST"), runtimeNow())
		if err != nil {
			fmt.Fprintln(stderr, "Paper day plan is invalid")
			return 1
		}
		switch *phaseValue {
		case "timer-specs":
			timers, timerErr := plan.PortfolioTimers()
			if plan.ValidateTrial() == nil {
				timers, timerErr = plan.Timers()
			}
			if timerErr != nil {
				fmt.Fprintln(stderr, "Paper day timer plan is invalid")
				return 1
			}
			return encode(stdout, stderr, map[string]any{"status": "planned", "timers": timers, "plan_sha256": planSHA, "simulation": true, "live_effect": "none"})
		case "trading-day":
			now := runtimeNow().In(paperday.Taipei())
			calendar, calendarErr := tradingcalendar.Load(filepath.Join(*repositoryRoot, "rules", "calendars", "taifex-"+now.Format("2006")+".json"))
			if calendarErr != nil {
				fmt.Fprintln(stderr, "Paper day calendar is unavailable")
				return 1
			}
			tradable, calendarErr := calendar.IsTradingDate(now)
			if calendarErr != nil {
				fmt.Fprintln(stderr, "Paper day calendar is unknown")
				return 1
			}
			state := "closed"
			if tradable {
				state = "open"
			}
			return encode(stdout, stderr, map[string]any{"status": "planned", "trading_date": now.Format(time.DateOnly), "market": state, "plan_sha256": planSHA, "simulation": true, "live_effect": "none"})
		case "premarket", "intraday", "session", "eod-safety", "failure-safety":
			action := map[string]paperday.Action{"premarket": paperday.ActionPremarketDecision, "intraday": paperday.ActionIntradayDecision, "session": paperday.ActionSession, "eod-safety": paperday.ActionEODSafety, "failure-safety": paperday.ActionFailureSafety}[*phaseValue]
			directive, resolveErr := plan.Resolve(action, runtimeNow())
			if resolveErr != nil {
				fmt.Fprintln(stderr, "Paper day action is outside its approved window")
				return 1
			}
			return encode(stdout, stderr, map[string]any{"status": "due", "directive": directive, "plan_sha256": planSHA, "simulation": true, "live_effect": "none"})
		default:
			fmt.Fprintln(stderr, "Paper day plan phase is invalid")
			return 2
		}
	case "propose":
		result, err := paperday.RunDecisionWorker(ctx, paperday.WorkerConfig{
			RepositoryRoot:     *repositoryRoot,
			TaskContextPath:    *taskContextPath,
			RunningImageDigest: os.Getenv("AIQL_IMAGE_DIGEST"),
			InputPath:          *inputSnapshotPath,
			PremarketPath:      *decisionPath,
			OutputPath:         *outputPath,
			Phase:              agentpaper.Phase(*phaseValue),
			Mode:               paperday.ProposalMode(*proposalMode),
			FallbackReason:     *fallbackReason,
			Now:                runtimeNow,
			Log:                stderr,
			ObserveUsage: func(usage paperday.ProviderUsage) {
				at := runtimeNow().In(paperday.Taipei())
				details := map[string]any{"phase": *phaseValue, "model": "gpt-5.6-sol", "input_tokens": usage.InputTokens, "output_tokens": usage.OutputTokens}
				if usage.CachedInputTokens != nil {
					details["cached_input_tokens"] = *usage.CachedInputTokens
				}
				operationRecorder.Record(operationlog.Event{Mode: "paper", TradingDate: at.Format(time.DateOnly), CycleID: "agent-paper-" + at.Format("20060102"), Component: "decision", Stage: "agent.usage", Status: "succeeded", OccurredAt: at, Details: details})
			},
		})
		if err != nil {
			fmt.Fprintln(stderr, "Paper day proposal failed closed:", err)
			return 1
		}
		return encode(stdout, stderr, result)
	case "capture-input":
		if *environment != cloudruntime.EnvironmentPaper || *repositoryRoot == "" || *taskContextPath == "" || *outputPath == "" {
			fmt.Fprintln(stderr, "Agent Paper input capture configuration is incomplete")
			return 2
		}
		var failedRoots []string
		if *failedMarketRoots != "" {
			failedRoots = strings.Split(*failedMarketRoots, ",")
		}
		snapshot, snapshotSHA, err := agentpaperexecution.CaptureAgentPaperInput(ctx, agentpaperexecution.AgentInputConfig{
			RepositoryRoot: *repositoryRoot, WorkspaceRoot: filepath.Join(*repositoryRoot, "workspace"), TaskContextPath: *taskContextPath,
			RunningImageDigest: os.Getenv("AIQL_IMAGE_DIGEST"), Phase: agentpaper.Phase(*phaseValue), PremarketDecision: *decisionPath, MarketBundleSHA256: *marketBundleSHA, Output: *outputPath, PreserveBrokerContext: *preserveBrokerContext, Now: runtimeNow, OperationLog: operationRecorder,
			DBPath: *dbPath, CashOnlyReason: *cashOnlyReason, FailedMarketRoots: failedRoots,
		})
		if err != nil {
			fmt.Fprintln(stderr, "Agent Paper input capture failed closed:", err)
			return 1
		}
		return encode(stdout, stderr, map[string]any{"status": "captured", "trading_date": snapshot.TradingDate, "phase": snapshot.Phase, "sha256": snapshotSHA, "new_risk_permitted": snapshot.NewRiskPermitted, "simulation": true, "live_effect": "none"})
	case "validate-input":
		snapshot, snapshotSHA, err := agentpaper.LoadInputSnapshot(*inputSnapshotPath)
		if err == nil && *taskContextPath != "" {
			contextValue, _, contextErr := agentpaper.LoadExecutionContext(*taskContextPath, *repositoryRoot, os.Getenv("AIQL_IMAGE_DIGEST"), runtimeNow())
			if contextErr != nil || agentpaper.ValidateInputSnapshotForContext(*repositoryRoot, snapshot, contextValue, runtimeNow()) != nil {
				err = agentpaper.ErrInvalidDecision
			}
		} else if err == nil && agentpaper.ValidateInputSnapshot(*repositoryRoot, snapshot, runtimeNow()) != nil {
			err = agentpaper.ErrInvalidDecision
		}
		if err != nil {
			fmt.Fprintln(stderr, "Agent Paper input snapshot is invalid")
			return 1
		}
		return encode(stdout, stderr, map[string]any{"status": "valid", "trading_date": snapshot.TradingDate, "phase": snapshot.Phase, "sha256": snapshotSHA, "simulation": true, "live_effect": "none"})
	case "validate-proposal":
		decision, err := agentpaper.LoadDecision(*decisionPath)
		var executionContext agentpaper.ExecutionContext
		var contextSHA string
		if err == nil && *taskContextPath != "" {
			executionContext, contextSHA, err = agentpaper.LoadExecutionContext(*taskContextPath, *repositoryRoot, os.Getenv("AIQL_IMAGE_DIGEST"), runtimeNow())
			if err == nil {
				err = executionContext.ValidateDecision(*repositoryRoot, contextSHA, decision, runtimeNow())
			}
		} else if err == nil {
			err = agentpaper.ValidateDecision(*repositoryRoot, decision, runtimeNow())
		}
		if err != nil {
			fmt.Fprintln(stderr, "Agent Paper proposal is invalid")
			return 1
		}
		if *inputSnapshotPath != "" {
			snapshot, snapshotSHA, inputErr := agentpaper.LoadInputSnapshot(*inputSnapshotPath)
			inputValid := inputErr == nil && agentpaper.ValidateDecisionInput(snapshot, snapshotSHA, decision) == nil
			if *taskContextPath != "" {
				inputValid = inputValid && agentpaper.ValidateInputSnapshotForContext(*repositoryRoot, snapshot, executionContext, decision.IssuedAt) == nil
			} else {
				inputValid = inputValid && agentpaper.ValidateInputSnapshot(*repositoryRoot, snapshot, decision.IssuedAt) == nil
			}
			if !inputValid {
				fmt.Fprintln(stderr, "Agent Paper proposal input binding is invalid")
				return 1
			}
		}
		return encode(stdout, stderr, map[string]any{"status": "proposal_valid", "cycle_id": decision.CycleID, "phase": decision.Phase, "simulation": true, "live_effect": "none"})
	case "accept-selection":
		if *environment != cloudruntime.EnvironmentPaper || *dbPath == "" {
			fmt.Fprintln(stderr, "canonical Paper environment is required")
			return 2
		}
		receipt, replayed, err := acceptDailySelection(ctx, *repositoryRoot, *dbPath, *taskContextPath, *inputSnapshotPath, *proposalPath, *premarketDecisionPath, runtimeNow, nil)
		if err != nil {
			fmt.Fprintln(stderr, "daily selection rejected:", err)
			return 1
		}
		execution, contextSHA, err := agentpaper.LoadExecutionContext(*taskContextPath, *repositoryRoot, os.Getenv("AIQL_IMAGE_DIGEST"), runtimeNow())
		if err != nil {
			fmt.Fprintln(stderr, err)
			return 1
		}
		if _, err = restoreDailyDecision(ctx, *repositoryRoot, *dbPath, receipt.TradingDate, receipt.Phase, execution, contextSHA); err != nil {
			fmt.Fprintln(stderr, err)
			return 1
		}
		if !replayed {
			path := filepath.Join(*repositoryRoot, "workspace", "automation", "agent-paper-inbox", receipt.TradingDate, string(receipt.Phase)+".json")
			decision, loadErr := agentpaper.LoadDecision(path)
			proposal, _, proposalErr := agentpaper.LoadDailyProposal(*proposalPath)
			if loadErr == nil {
				details := map[string]any{"phase": receipt.Phase, "action": decision.Action, "side": decision.Side, "strategy_id": decision.Strategy.ID, "strategy_version": decision.Strategy.Version, "rationale": decision.Rationale, "origin": decision.Origin, "decision_sha256": receipt.DecisionSHA256, "input_sha256": receipt.InputSHA256}
				if receipt.SignalEvaluation != nil {
					details["signal_evaluation"] = receipt.SignalEvaluation
				}
				if proposalErr == nil && len(proposal.Intents) > 0 {
					intents := make([]map[string]any, 0, len(proposal.Intents))
					for _, intent := range proposal.Intents {
						intents = append(intents, map[string]any{"strategy_id": intent.Strategy.ID, "strategy_version": intent.Strategy.Version, "side": intent.Side, "contracts": intent.Contracts, "reason": intent.Reason})
					}
					details["intents"] = intents
					details["net_target"] = proposal.NetTarget
				}
				operationRecorder.Record(operationlog.Event{Mode: "paper", TradingDate: receipt.TradingDate, CycleID: decision.CycleID, Component: "decision", Stage: "agent.decision", Status: "succeeded", OccurredAt: runtimeNow().In(paperday.Taipei()), Details: details})
			}
		}
		return encode(stdout, stderr, map[string]any{"status": "accepted", "receipt": receipt, "idempotent_replay": replayed, "live_effect": "none"})
	case "accept-decision":
		if *repositoryRoot == "" || *inputSnapshotPath == "" || *decisionPath == "" || *taskContextPath == "" || !*requireRuntimeImage {
			fmt.Fprintln(stderr, "Paper day decision handoff configuration is incomplete")
			return 2
		}
		contextValue, contextSHA, contextErr := agentpaper.LoadExecutionContext(*taskContextPath, *repositoryRoot, os.Getenv("AIQL_IMAGE_DIGEST"), runtimeNow())
		if contextErr != nil {
			fmt.Fprintln(stderr, "Paper day active Context is invalid")
			return 1
		}
		if contextValue.IsDailySelection() && *environment == cloudruntime.EnvironmentPaper {
			decision, _, err := agentpaper.LoadDecisionWithSHA(*decisionPath)
			if err != nil || *dbPath == "" {
				fmt.Fprintln(stderr, "daily selection requires the canonical acceptance entry")
				return 1
			}
			store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: *dbPath})
			if err != nil {
				fmt.Fprintln(stderr, err)
				return 1
			}
			defer store.Close()
			prior, found, err := store.AcceptedDailyDecision(ctx, decision.TradingDate, decision.Phase)
			decisionRaw, decisionErr := os.ReadFile(*decisionPath)
			inputRaw, inputErr := os.ReadFile(*inputSnapshotPath)
			if err != nil || !found || decisionErr != nil || inputErr != nil || !bytes.Equal(prior.DecisionBytes, decisionRaw) || !bytes.Equal(prior.InputBytes, inputRaw) || decision.Binding.TaskContextSHA256 != contextSHA {
				fmt.Fprintln(stderr, "daily decisions must use accept-selection")
				return 1
			}
			return encode(stdout, stderr, map[string]any{"status": "accepted", "idempotent_replay": true, "live_effect": "none"})
		}
		plan, planSHA, err := loadPaperDayPlan(*repositoryRoot, *taskContextPath, os.Getenv("AIQL_IMAGE_DIGEST"), runtimeNow())
		if err != nil {
			fmt.Fprintln(stderr, "Paper day plan is invalid")
			return 1
		}
		handoff, err := paperday.NewHandoff(plan, contextValue, contextSHA, *repositoryRoot, os.Getenv("AIQL_IMAGE_DIGEST"), runtimeNow)
		if err != nil {
			fmt.Fprintln(stderr, "Paper day decision handoff is unavailable")
			return 1
		}
		receipt, err := handoff.Accept(*inputSnapshotPath, *decisionPath, *taskContextPath, *premarketDecisionPath)
		if err != nil {
			fmt.Fprintln(stderr, "Paper day decision failed closed:", err)
			return 1
		}

		decision, decisionErr := agentpaper.LoadDecision(*decisionPath)
		profile, profileErr := paperday.LoadExecutionProfile(*repositoryRoot, contextValue)
		prompt, promptErr := profile.Prompt(receipt.Phase)
		promptPath := filepath.Join(*repositoryRoot, "workspace", "automation", "prompts", prompt.Name)
		promptSHA, promptErr := runtimeFileSHA256(promptPath)
		decisionSHA, digestErr := runtimeFileSHA256(*decisionPath)
		if decisionErr == nil && profileErr == nil && promptErr == nil && digestErr == nil {
			operationRecorder.Record(operationlog.Event{Mode: "paper", TradingDate: receipt.TradingDate, CycleID: decision.CycleID, Component: "decision", Stage: "agent.decision", Status: "succeeded", OccurredAt: runtimeNow().In(paperday.Taipei()), Details: map[string]any{"phase": receipt.Phase, "action": receipt.Action, "side": decision.Side, "strategy_id": decision.Strategy.ID, "strategy_version": decision.Strategy.Version, "rationale": decision.Rationale, "model": "gpt-5.6-sol", "prompt_version": prompt.Version, "prompt_sha256": promptSHA, "decision_sha256": decisionSHA, "input_sha256": receipt.InputSHA256}})
		}
		return encode(stdout, stderr, map[string]any{"status": "accepted", "receipt": receipt, "plan_sha256": planSHA, "simulation": true, "live_effect": "none"})
	case "observe-night-session", "invalidate-review-source", "daily-review", "shadow-ledger", "resume-strategy":
		if command != "paper-portfolio" || *environment != cloudruntime.EnvironmentPaper || *dbPath == "" || *repositoryRoot == "" || *taskContextPath == "" && dispatchCommand != "daily-review" && dispatchCommand != "invalidate-review-source" && dispatchCommand != "shadow-ledger" && dispatchCommand != "resume-strategy" || dispatchCommand == "shadow-ledger" && *tradingDateValue == "" || dispatchCommand == "resume-strategy" && (*selectionStrategy == "" || *selectionVersion == "") {
			fmt.Fprintln(stderr, "Portfolio review observation requires active Paper Program and SQLite")
			return 2
		}
		result, reviewErr := runPortfolioReviewCommand(ctx, portfolioReviewCommandConfig{Action: dispatchCommand, RepositoryRoot: *repositoryRoot, DBPath: *dbPath, ProgramPath: *taskContextPath, TradingDate: *tradingDateValue, ResultSHA: *portfolioResultSHA, TargetEventHash: *portfolioSourceEventHash, CorrectionReason: *portfolioCorrectionReason, StrategyID: *selectionStrategy, StrategyVersion: *selectionVersion, Now: runtimeNow})
		if reviewErr != nil {
			fmt.Fprintln(stderr, "Portfolio review observation failed:", reviewErr)
			return 1
		}
		return encode(stdout, stderr, result)
	case "notification":
		components := map[string]bool{"premarket": true, "intraday": true, "session": true, "eod": true, "market-closed": true, "review": true}
		statuses := map[string]bool{"ready": true, "runtime": true, "fallback": true, "safe": true, "failed": true, "closed": true, "attention": true}
		if *environment != cloudruntime.EnvironmentPaper || *dbPath == "" || !components[*notificationComponent] || !statuses[*notificationStatus] || *notificationOperation != "check" && *notificationOperation != "mark" {
			fmt.Fprintln(stderr, "Paper day notification configuration is invalid")
			return 2
		}
		store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: *dbPath})
		if err != nil {
			fmt.Fprintln(stderr, "Paper day notification SQLite is unavailable")
			return 1
		}
		defer store.Close()
		tradingDate := runtimeNow().In(paperday.Taipei()).Format(time.DateOnly)
		key := "agent-paper-notification:" + tradingDate + ":" + *notificationComponent + ":" + *notificationStatus
		delivered, err := store.AgentPaperNotificationDelivered(ctx, key)
		if err != nil {
			fmt.Fprintln(stderr, "Paper day notification Evidence is unavailable")
			return 1
		}
		if *notificationOperation == "mark" && !delivered {
			if _, err = store.RecordAgentPaperNotificationDelivered(ctx, key, runtimeNow()); err != nil {
				fmt.Fprintln(stderr, "Paper day notification Evidence could not be recorded")
				return 1
			}
			delivered = true
		}
		return encode(stdout, stderr, map[string]any{"status": "observed", "trading_date": tradingDate, "component": *notificationComponent, "notification_status": *notificationStatus, "delivered": delivered, "simulation": true, "live_effect": "none"})
	case "status", "rehearse-control", "activate":
		if *environment != cloudruntime.EnvironmentPaper || *dbPath == "" || *repositoryRoot == "" || *taskContextPath == "" {
			fmt.Fprintln(stderr, "Agent Paper control configuration is incomplete")
			return 2
		}
		databaseDir := filepath.Clean(filepath.Dir(*dbPath))
		if filepath.Clean(filepath.Dir(*taskContextPath)) != databaseDir {
			fmt.Fprintln(stderr, "Agent Paper control context must use the canonical runtime directory")
			return 2
		}
		loadContext := agentpaper.LoadExecutionContext
		if dispatchCommand == "rehearse-control" {
			loadContext = agentpaper.LoadControlRehearsalContext
		}
		contextValue, contextSHA, err := loadContext(*taskContextPath, *repositoryRoot, os.Getenv("AIQL_IMAGE_DIGEST"), runtimeNow())
		if err != nil {
			if dispatchCommand == "status" {
				plan, _, planErr := paperday.LoadDaily(*repositoryRoot)
				host, hostErr := paperday.LoadHostSnapshot(*hostSnapshotPath)
				if planErr == nil && hostErr == nil {
					observation := plan.Observe(runtimeNow(), opsruntime.AgentPaperControlStatus{}, nil, nil, host)
					observation.Unknowns = append(observation.Unknowns, "active_runtime_context")
					return encode(stdout, stderr, map[string]any{"status": "observed", "context_valid": false, "observation": observation, "simulation": true, "live_effect": "none"})
				}
			}
			fmt.Fprintln(stderr, "Agent Paper control context is invalid")
			return 1
		}
		store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: *dbPath})
		if err != nil {
			fmt.Fprintln(stderr, "Agent Paper SQLite is unavailable")
			return 1
		}
		defer store.Close()
		if dispatchCommand == "rehearse-control" {
			status, smokeErr := store.RecordAgentPaperControlSmoke(ctx, contextValue.ReleaseID(), contextSHA, runtimeNow())
			if smokeErr != nil {
				fmt.Fprintln(stderr, "Agent Paper control rehearsal failed closed:", smokeErr)
				return 1
			}
			return encode(stdout, stderr, map[string]any{"status": "passed", "control": status, "task_context_sha256": contextSHA, "exact_image_digest": os.Getenv("AIQL_IMAGE_DIGEST"), "execution_scope": "isolated_control_lifecycle", "observed_at": runtimeNow(), "zero_transaction_authority": true, "market_access": false, "portfolio_access": false, "risk_access": false, "broker_access": false, "simulation_access": false, "live_effect": "none"})
		}
		status, statusErr := store.AgentPaperControlStatus(ctx, contextValue.ReleaseID())
		if statusErr != nil {
			fmt.Fprintln(stderr, "Agent Paper control status failed closed:", statusErr)
			return 1
		}
		if dispatchCommand == "activate" {
			want := filepath.Join(databaseDir, "agent-paper-runtime-context.json")
			if filepath.Clean(*installContextPath) != want || status.ReleaseState != "canary" && status.ReleaseState != "operational_ready" {
				fmt.Fprintln(stderr, "Agent Paper activation requires a canary release and canonical context target")
				return 1
			}
			if err = installAgentPaperContext(*taskContextPath, want); err != nil {
				fmt.Fprintln(stderr, "Agent Paper context installation failed closed")
				return 1
			}
		}
		if dispatchCommand == "status" {
			plan, planSHA, planErr := loadPaperDayPlan(*repositoryRoot, *taskContextPath, os.Getenv("AIQL_IMAGE_DIGEST"), runtimeNow())
			if planErr != nil {
				fmt.Fprintln(stderr, "Paper day plan is invalid")
				return 1
			}
			results, resultErr := store.AgentPaperDayResults(ctx, contextValue.ReleaseID())
			if resultErr != nil {
				fmt.Fprintln(stderr, "Paper day Evidence is unavailable")
				return 1
			}
			states, stateErr := store.AgentPaperStates(ctx, contextValue.ReleaseID(), runtimeNow().In(paperday.Taipei()).Format(time.DateOnly))
			if stateErr != nil {
				fmt.Fprintln(stderr, "Paper day state Evidence is unavailable")
				return 1
			}
			hostSnapshot, hostErr := paperday.LoadHostSnapshot(*hostSnapshotPath)
			if hostErr != nil {
				fmt.Fprintln(stderr, "Paper day Host observation is invalid")
				return 1
			}
			if hostSnapshot == nil {
				hostSnapshot = &paperday.HostSnapshot{CapturedAt: runtimeNow()}
			}
			position, positionErr := agentpaperexecution.ObserveAgentPaperPosition(ctx, *repositoryRoot, filepath.Join(*repositoryRoot, "workspace"), contextValue.TaskID(), runtimeNow)
			if positionErr == nil {
				hostSnapshot.PositionVerified = position.Verified
				hostSnapshot.PositionContracts = position.Contracts
			}
			observation := plan.Observe(runtimeNow(), status, states, results, hostSnapshot)
			return encode(stdout, stderr, map[string]any{"status": "observed", "observation": observation, "task_context_sha256": contextSHA, "plan_sha256": planSHA, "simulation": true, "live_effect": "none"})
		}
		return encode(stdout, stderr, map[string]any{"status": "valid", "control": status, "task_context_sha256": contextSHA, "simulation": true, "live_effect": "none"})
	case "trade-report":
		if *environment != cloudruntime.EnvironmentPaper || *repositoryRoot == "" || *dbPath == "" || *taskContextPath == "" {
			fmt.Fprintln(stderr, "trade report requires the active Paper context")
			return 2
		}
		contextValue, _, contextErr := agentpaper.LoadExecutionContext(*taskContextPath, *repositoryRoot, os.Getenv("AIQL_IMAGE_DIGEST"), runtimeNow())
		if contextErr != nil {
			fmt.Fprintln(stderr, "trade report context is invalid")
			return 1
		}
		data, reportErr := agentpaperexecution.ObserveAgentPaperProfitLoss(ctx, *repositoryRoot, filepath.Join(*repositoryRoot, "workspace"), contextValue.TaskID(), *tradingDateValue, runtimeNow)
		if reportErr != nil {
			fmt.Fprintln(stderr, "simulation profit-loss evidence is unavailable")
			return 1
		}
		store, storeErr := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: *dbPath})
		if storeErr != nil {
			fmt.Fprintln(stderr, "trade report store is unavailable")
			return 1
		}
		defer store.Close()
		cycleID := "agent-paper-" + strings.ReplaceAll(*tradingDateValue, "-", "")
		if storeErr = store.RecordAgentPaperState(ctx, opsruntime.AgentPaperStateInput{ReleaseID: contextValue.ReleaseID(), CycleID: cycleID, State: "broker_profit_loss_observed", Details: data, At: runtimeNow()}); storeErr != nil {
			fmt.Fprintln(stderr, "trade report could not be preserved")
			return 1
		}
		return encode(stdout, stderr, map[string]any{"status": "observed", "trade_report": data, "saved_to_sqlite": true, "live_effect": "none"})
	case "timeline":
		if *operationLogPath == "" || *tradingDateValue == "" {
			fmt.Fprintln(stderr, "Paper/Live operation timeline configuration is incomplete")
			return 2
		}
		events, err := operationlog.Timeline(ctx, *operationLogPath, *operationMode, *tradingDateValue)
		if err != nil {
			fmt.Fprintln(stderr, "Paper/Live operation timeline is unavailable")
			return 1
		}
		page, next, pageErr := timelinePage(events, *pageOffset)
		if pageErr != nil {
			fmt.Fprintln(stderr, pageErr)
			return 2
		}
		return encode(stdout, stderr, map[string]any{"status": "observed", "mode": *operationMode, "trading_date": *tradingDateValue, "event_count": len(events), "events": page, "page_offset": *pageOffset, "next_offset": next, "live_effect": "none"})
	case "replay-entry":
		if *environment != cloudruntime.EnvironmentPaper || *repositoryRoot == "" || *decisionPath == "" || *operationLogPath == "" || *replayID == "" || !*confirmSimulation {
			fmt.Fprintln(stderr, "Agent Paper entry replay configuration is incomplete")
			return 2
		}
		replayResult, err := agentpaperexecution.ReplayAgentEntry(ctx, agentpaperexecution.ReplayEntryConfig{RepositoryRoot: *repositoryRoot, WorkspaceRoot: filepath.Join(*repositoryRoot, "workspace"), DecisionPath: *decisionPath, ReplayID: *replayID, OperationLog: operationRecorder, Now: runtimeNow})
		if err != nil {
			fmt.Fprintln(stderr, "Agent Paper entry replay failed safely:", err)
			_ = encode(stdout, stderr, replayResult)
			return 1
		}
		return encode(stdout, stderr, replayResult)
	case "session":
		if *environment != cloudruntime.EnvironmentPaper || *dbPath == "" || *repositoryRoot == "" || *decisionPath == "" || *inputSnapshotPath == "" || *intradayDecisionPath == "" || *intradayInputSnapshotPath == "" || *taskContextPath == "" {
			fmt.Fprintln(stderr, "Agent Paper session configuration is incomplete")
			return 2
		}
		now := runtimeNow().In(time.FixedZone("Asia/Taipei", 8*60*60))
		calendar, err := tradingcalendar.Load(filepath.Join(*repositoryRoot, "rules", "calendars", "taifex-"+now.Format("2006")+".json"))
		if err != nil {
			fmt.Fprintln(stderr, "Agent Paper calendar is unavailable")
			return 1
		}
		tradable, err := calendar.IsTradingDate(now)
		if err != nil || !tradable {
			fmt.Fprintln(stderr, "Agent Paper entry window is unavailable")
			return 1
		}
		tradingDates, err := recentTradingDates(calendar, now, 3)
		if err != nil {
			fmt.Fprintln(stderr, "Agent Paper trading-date sequence is unavailable")
			return 1
		}
		result, err := agentpaperexecution.RunAgentSession(ctx, agentpaperexecution.AgentSessionConfig{
			RepositoryRoot: *repositoryRoot, WorkspaceRoot: filepath.Join(*repositoryRoot, "workspace"), DBPath: *dbPath,
			TaskContextPath: *taskContextPath, PremarketDecision: *decisionPath, PremarketInputSnapshot: *inputSnapshotPath,
			IntradayDecision: *intradayDecisionPath, IntradayInputSnapshot: *intradayInputSnapshotPath,
			RunningImageDigest: os.Getenv("AIQL_IMAGE_DIGEST"), TradingDates: tradingDates, OperationLog: operationRecorder, OperationMode: "paper", Now: runtimeNow,
		})
		if err != nil {
			fmt.Fprintln(stderr, "Agent Paper session failed closed:", err)
			_ = encode(stdout, stderr, result)
			return 1
		}
		return encode(stdout, stderr, result)
	case "eod-safety":
		if *environment != cloudruntime.EnvironmentPaper || *dbPath == "" || *repositoryRoot == "" || *decisionPath == "" || *taskContextPath == "" {
			fmt.Fprintln(stderr, "Agent Paper end-of-day safety configuration is incomplete")
			return 2
		}
		result, err := agentpaperexecution.RunAgentEODSafety(ctx, agentpaperexecution.AgentSessionConfig{
			RepositoryRoot: *repositoryRoot, WorkspaceRoot: filepath.Join(*repositoryRoot, "workspace"), DBPath: *dbPath,
			TaskContextPath: *taskContextPath, PremarketDecision: *decisionPath, IntradayDecision: *intradayDecisionPath,
			RunningImageDigest: os.Getenv("AIQL_IMAGE_DIGEST"), FailureTriggered: *failureTriggered, OperationLog: operationRecorder, OperationMode: "paper", Now: runtimeNow,
		})
		if err != nil {
			fmt.Fprintln(stderr, "Agent Paper end-of-day safety failed closed:", err)
			_ = encode(stdout, stderr, result)
			return 1
		}
		return encode(stdout, stderr, result)
	case "serve", "check":
		config := cloudruntime.Config{Environment: *environment, DBPath: *dbPath, HealthPath: *healthPath, InitializeIfMissing: *initializeIfMissing}
		host, err := cloudruntime.New(config)
		if err != nil {
			fmt.Fprintln(stderr, err)
			return 2
		}
		if command == "serve" {
			if *readAPISocket != "" {
				executable, exeErr := os.Executable()
				if host.Environment() != cloudruntime.EnvironmentPaper || *repositoryRoot == "" || exeErr != nil {
					fmt.Fprintln(stderr, "read API configuration is invalid")
					return 2
				}
				readAPIArgs := []string{"read-api", "--environment", "paper", "--db", *dbPath, "--repository-root", *repositoryRoot, "--socket", *readAPISocket}
				if *operationLogPath != "" {
					readAPIArgs = append(readAPIArgs, "--operation-log-db", *operationLogPath)
				}
				go superviseReadAPI(ctx, executable, readAPIArgs, stderr)
			}
			if err = host.Run(ctx); err != nil {
				fmt.Fprintln(stderr, err)
				return 1
			}
			return 0
		}
		health, err := host.Check(ctx)
		if err != nil {
			fmt.Fprintln(stderr, err)
			return 1
		}
		return encode(stdout, stderr, health)
	default:
		fmt.Fprintln(stderr, "command must be serve, check, or paper-day")
		return 2
	}
}

func installAgentPaperContext(source, target string) error {
	raw, err := os.ReadFile(source)
	if err != nil {
		return err
	}
	temporary := target + ".pending"
	if filepath.Clean(source) == filepath.Clean(temporary) {
		temporary = target + ".installing"
	}
	if err = os.WriteFile(temporary, raw, 0o600); err != nil {
		return err
	}
	if err = os.Rename(temporary, target); err != nil {
		_ = os.Remove(temporary)
		return err
	}
	return nil
}

func recentTradingDates(calendar tradingcalendar.Calendar, now time.Time, count int) ([]string, error) {
	result := []string{}
	for day, attempts := now, 0; len(result) < count && attempts < 31; day, attempts = day.AddDate(0, 0, -1), attempts+1 {
		trading, err := calendar.IsTradingDate(day)
		if err != nil {
			return nil, err
		}
		if trading {
			result = append(result, day.Format(time.DateOnly))
		}
	}
	if len(result) != count {
		return nil, fmt.Errorf("insufficient official trading dates")
	}
	for left, right := 0, len(result)-1; left < right; left, right = left+1, right-1 {
		result[left], result[right] = result[right], result[left]
	}
	return result, nil
}

func operationResultDetails(exitCode int, failure error) map[string]any {
	details := map[string]any{"exit_code": exitCode}
	if exitCode != 0 {
		for key, value := range agentpaperexecution.SnapshotFailureDetails(failure) {
			details[key] = value
		}
	}
	return details
}

func encode(stdout, stderr io.Writer, value any) int {
	if err := json.NewEncoder(stdout).Encode(value); err != nil {
		fmt.Fprintln(stderr, err)
		return 1
	}
	return 0
}

func runtimeFileSHA256(path string) (string, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return "", err
	}
	value := sha256.Sum256(raw)
	return hex.EncodeToString(value[:]), nil
}
