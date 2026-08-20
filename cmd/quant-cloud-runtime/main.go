package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/cloudruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

var runtimeNow = time.Now

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }

func run(arguments []string, stdout, stderr io.Writer) int {
	if len(arguments) == 0 {
		fmt.Fprintln(stderr, "usage: quant-cloud-runtime serve|check|capture-agent-paper-input|validate-agent-paper-input|validate-agent-paper-decision|agent-paper-status|rehearse-agent-paper-control|activate-agent-paper-canary|run-agent-paper-session|flatten-agent-paper-session")
		return 2
	}
	command := arguments[0]
	flags := flag.NewFlagSet(command, flag.ContinueOnError)
	flags.SetOutput(stderr)
	environment := flags.String("environment", "", "development or operational")
	dbPath := flags.String("db", "", "canonical SQLite path")
	healthPath := flags.String("health", "/run/aiql/health.json", "ephemeral health path")
	initializeIfMissing := flags.Bool("initialize-if-missing", false, "create canonical SQLite on explicit first boot")
	repositoryRoot := flags.String("repository-root", "", "repository root for immutable bindings")
	decisionPath := flags.String("decision", "", "Agent Paper decision JSON")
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
	if err := flags.Parse(arguments[1:]); err != nil || flags.NArg() != 0 {
		return 2
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	switch command {
	case "capture-agent-paper-input":
		if *environment != "operational" || *repositoryRoot == "" || *taskContextPath == "" || *outputPath == "" {
			fmt.Fprintln(stderr, "Agent Paper input capture configuration is incomplete")
			return 2
		}
		snapshot, snapshotSHA, err := agentpaperexecution.CaptureAgentPaperInput(ctx, agentpaperexecution.AgentInputConfig{
			RepositoryRoot: *repositoryRoot, WorkspaceRoot: filepath.Join(*repositoryRoot, "workspace"), TaskContextPath: *taskContextPath,
			RunningImageDigest: os.Getenv("AIQL_IMAGE_DIGEST"), Phase: agentpaper.Phase(*phaseValue), PremarketDecision: *decisionPath, MarketBundleSHA256: *marketBundleSHA, Output: *outputPath, Now: runtimeNow,
		})
		if err != nil {
			fmt.Fprintln(stderr, "Agent Paper input capture failed closed:", err)
			return 1
		}
		return encode(stdout, stderr, map[string]any{"status": "captured", "trading_date": snapshot.TradingDate, "phase": snapshot.Phase, "sha256": snapshotSHA, "new_risk_permitted": snapshot.NewRiskPermitted, "simulation": true, "live_effect": "none"})
	case "validate-agent-paper-input":
		snapshot, snapshotSHA, err := agentpaper.LoadInputSnapshot(*inputSnapshotPath)
		if err != nil || agentpaper.ValidateInputSnapshot(*repositoryRoot, snapshot, runtimeNow()) != nil {
			fmt.Fprintln(stderr, "Agent Paper input snapshot is invalid")
			return 1
		}
		return encode(stdout, stderr, map[string]any{"status": "valid", "trading_date": snapshot.TradingDate, "phase": snapshot.Phase, "sha256": snapshotSHA, "simulation": true, "live_effect": "none"})
	case "validate-agent-paper-decision":
		decision, err := agentpaper.LoadDecision(*decisionPath)
		if err != nil || agentpaper.ValidateDecision(*repositoryRoot, decision, runtimeNow()) != nil {
			fmt.Fprintln(stderr, "Agent Paper decision is invalid")
			return 1
		}
		if *inputSnapshotPath != "" {
			snapshot, snapshotSHA, inputErr := agentpaper.LoadInputSnapshot(*inputSnapshotPath)
			imageErr := error(nil)
			if *requireRuntimeImage {
				imageErr = agentpaper.ValidateInputRuntime(snapshot, os.Getenv("AIQL_IMAGE_DIGEST"))
			}
			if inputErr != nil || agentpaper.ValidateInputSnapshot(*repositoryRoot, snapshot, decision.IssuedAt) != nil || agentpaper.ValidateDecisionInput(snapshot, snapshotSHA, decision) != nil || imageErr != nil {
				fmt.Fprintln(stderr, "Agent Paper decision input binding is invalid")
				return 1
			}
		}
		return encode(stdout, stderr, map[string]any{"status": "valid", "cycle_id": decision.CycleID, "phase": decision.Phase, "simulation": true, "live_effect": "none"})
	case "agent-paper-status", "rehearse-agent-paper-control", "activate-agent-paper-canary":
		if *environment != "operational" || *dbPath == "" || *repositoryRoot == "" || *taskContextPath == "" {
			fmt.Fprintln(stderr, "Agent Paper control configuration is incomplete")
			return 2
		}
		databaseDir := filepath.Clean(filepath.Dir(*dbPath))
		if filepath.Clean(filepath.Dir(*taskContextPath)) != databaseDir {
			fmt.Fprintln(stderr, "Agent Paper control context must use the canonical runtime directory")
			return 2
		}
		contextValue, contextSHA, err := agentpaper.LoadRuntimeContext(*taskContextPath, *repositoryRoot, os.Getenv("AIQL_IMAGE_DIGEST"), runtimeNow())
		if err != nil {
			fmt.Fprintln(stderr, "Agent Paper control context is invalid")
			return 1
		}
		store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: *dbPath})
		if err != nil {
			fmt.Fprintln(stderr, "Agent Paper operational SQLite is unavailable")
			return 1
		}
		defer store.Close()
		if command == "rehearse-agent-paper-control" {
			status, smokeErr := store.RecordAgentPaperControlSmoke(ctx, contextValue.OperationalReleaseID, contextSHA, runtimeNow())
			if smokeErr != nil {
				fmt.Fprintln(stderr, "Agent Paper control rehearsal failed closed:", smokeErr)
				return 1
			}
			return encode(stdout, stderr, map[string]any{"status": "passed", "control": status, "task_context_sha256": contextSHA, "zero_transaction_authority": true, "market_access": false, "portfolio_access": false, "risk_access": false, "broker_access": false, "simulation_access": false, "live_effect": "none"})
		}
		status, statusErr := store.AgentPaperControlStatus(ctx, contextValue.OperationalReleaseID)
		if statusErr != nil {
			fmt.Fprintln(stderr, "Agent Paper control status failed closed:", statusErr)
			return 1
		}
		if command == "activate-agent-paper-canary" {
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
		return encode(stdout, stderr, map[string]any{"status": "valid", "control": status, "task_context_sha256": contextSHA, "simulation": true, "live_effect": "none"})
	case "run-agent-paper-session":
		if *environment != "operational" || *dbPath == "" || *repositoryRoot == "" || *decisionPath == "" || *inputSnapshotPath == "" || *intradayDecisionPath == "" || *intradayInputSnapshotPath == "" || *taskContextPath == "" {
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
		if err != nil || !tradable || now.Hour() != 8 || now.Minute() < 30 || now.Minute() > 44 {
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
			RunningImageDigest: os.Getenv("AIQL_IMAGE_DIGEST"), TradingDates: tradingDates, Now: runtimeNow,
		})
		if err != nil {
			fmt.Fprintln(stderr, "Agent Paper session failed closed:", err)
			_ = encode(stdout, stderr, result)
			return 1
		}
		return encode(stdout, stderr, result)
	case "flatten-agent-paper-session":
		if *environment != "operational" || *dbPath == "" || *repositoryRoot == "" || *decisionPath == "" || *taskContextPath == "" {
			fmt.Fprintln(stderr, "Agent Paper end-of-day safety configuration is incomplete")
			return 2
		}
		now := runtimeNow().In(time.FixedZone("Asia/Taipei", 8*60*60))
		scheduledWindow := now.Hour() == 13 && now.Minute() >= 46 && now.Minute() <= 59
		failureWindow := *failureTriggered && (now.Hour() > 8 || now.Hour() == 8 && now.Minute() >= 30) && (now.Hour() < 14)
		if !scheduledWindow && !failureWindow {
			fmt.Fprintln(stderr, "Agent Paper end-of-day safety window is unavailable")
			return 1
		}
		result, err := agentpaperexecution.RunAgentEODSafety(ctx, agentpaperexecution.AgentSessionConfig{
			RepositoryRoot: *repositoryRoot, WorkspaceRoot: filepath.Join(*repositoryRoot, "workspace"), DBPath: *dbPath,
			TaskContextPath: *taskContextPath, PremarketDecision: *decisionPath, IntradayDecision: *intradayDecisionPath,
			RunningImageDigest: os.Getenv("AIQL_IMAGE_DIGEST"), FailureTriggered: *failureTriggered, Now: runtimeNow,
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
		fmt.Fprintln(stderr, "command must be serve, check, capture-agent-paper-input, validate-agent-paper-input, validate-agent-paper-decision, agent-paper-status, rehearse-agent-paper-control, activate-agent-paper-canary, run-agent-paper-session, or flatten-agent-paper-session")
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

func encode(stdout, stderr io.Writer, value any) int {
	if err := json.NewEncoder(stdout).Encode(value); err != nil {
		fmt.Fprintln(stderr, err)
		return 1
	}
	return 0
}
