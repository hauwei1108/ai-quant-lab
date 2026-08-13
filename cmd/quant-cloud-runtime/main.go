package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/cloudruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/diagnosticpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

var runtimeNow = time.Now

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }

func run(arguments []string, stdout, stderr io.Writer) int {
	if len(arguments) == 0 {
		fmt.Fprintln(stderr, "usage: quant-cloud-runtime serve|check|rehearse-diagnostic-paper|schedule-diagnostic-paper|diagnostic-paper-status --environment development|operational --db PATH")
		return 2
	}
	command := arguments[0]
	flags := flag.NewFlagSet(command, flag.ContinueOnError)
	flags.SetOutput(stderr)
	environment := flags.String("environment", "", "development or operational")
	dbPath := flags.String("db", "", "canonical SQLite path")
	healthPath := flags.String("health", "/run/aiql/health.json", "ephemeral health path")
	initializeIfMissing := flags.Bool("initialize-if-missing", false, "create the canonical SQLite store on explicit first boot")
	cycleID := flags.String("cycle-id", "", "diagnostic Paper cycle id")
	taskContextPath := flags.String("task-context", "", "active diagnostic Paper Task Context JSON")
	if err := flags.Parse(arguments[1:]); err != nil || flags.NArg() != 0 {
		return 2
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if command == "diagnostic-paper-status" {
		return diagnosticPaperStatus(ctx, *environment, *dbPath, *cycleID, stdout, stderr)
	}
	if command == "schedule-diagnostic-paper" {
		return scheduleDiagnosticPaper(ctx, *environment, *dbPath, *cycleID, *taskContextPath, stdout, stderr)
	}
	if command == "rehearse-diagnostic-paper" {
		if *environment != "operational" || *cycleID == "" {
			fmt.Fprintln(stderr, "diagnostic Paper rehearsal is unavailable")
			return 2
		}
		result, rehearsalErr := diagnosticpaper.Rehearse(ctx, *cycleID)
		if rehearsalErr != nil {
			fmt.Fprintln(stderr, rehearsalErr)
			return 1
		}
		if encodeErr := json.NewEncoder(stdout).Encode(result); encodeErr != nil {
			fmt.Fprintln(stderr, encodeErr)
			return 1
		}
		return 0
	}
	config := cloudruntime.Config{Environment: *environment, DBPath: *dbPath, HealthPath: *healthPath, InitializeIfMissing: *initializeIfMissing}
	if command == "serve" && *environment == "operational" {
		root := os.Getenv("AIQL_REPOSITORY_ROOT")
		worker, workerErr := diagnosticpaper.NewWorker(diagnosticpaper.WorkerConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(root, "workspace"), DBPath: *dbPath})
		if workerErr != nil {
			fmt.Fprintln(stderr, workerErr)
			return 2
		}
		config.DiagnosticPaper = worker
	}
	host, err := cloudruntime.New(config)
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 2
	}
	switch command {
	case "serve":
		if err = host.Run(ctx); err != nil {
			fmt.Fprintln(stderr, err)
			return 1
		}
		return 0
	case "check":
		health, checkErr := host.Check(ctx)
		if checkErr != nil {
			fmt.Fprintln(stderr, checkErr)
			return 1
		}
		if err = json.NewEncoder(stdout).Encode(health); err != nil {
			fmt.Fprintln(stderr, err)
			return 1
		}
		return 0
	default:
		fmt.Fprintln(stderr, "command must be serve, check, rehearse-diagnostic-paper, schedule-diagnostic-paper, or diagnostic-paper-status")
		return 2
	}
}

func scheduleDiagnosticPaper(ctx context.Context, environment, dbPath, cycleID, taskContextPath string, stdout, stderr io.Writer) int {
	if environment != "operational" || dbPath == "" || cycleID == "" {
		fmt.Fprintln(stderr, "scheduled diagnostic Paper is unavailable")
		return 2
	}
	now := runtimeNow().In(time.FixedZone("Asia/Taipei", 8*60*60))
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 1
	}
	defer store.Close()
	expired, err := store.DiagnosticPaperExpired(ctx)
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 1
	}
	if expired {
		fmt.Fprintln(stderr, "diagnostic Paper has already completed")
		return 4
	}
	root := os.Getenv("AIQL_REPOSITORY_ROOT")
	taskContext, taskContextSHA, err := diagnosticpaper.LoadTaskContext(taskContextPath, root, os.Getenv("AIQL_IMAGE_DIGEST"), now)
	if err != nil {
		fmt.Fprintln(stderr, "scheduled diagnostic Paper requires an active Task Context")
		return 1
	}
	if cycleID != "diagnostic-"+now.Format("20060102") || now.Hour() != 8 || now.Minute() < 45 || now.Minute() > 59 {
		fmt.Fprintln(stderr, "scheduled diagnostic Paper window is unavailable")
		return 1
	}
	calendar, err := tradingcalendar.Load(filepath.Join(root, "rules", "calendars", "taifex-"+now.Format("2006")+".json"))
	if err != nil {
		fmt.Fprintln(stderr, "scheduled diagnostic Paper calendar is unavailable")
		return 1
	}
	tradingDate, err := calendar.IsTradingDate(now)
	if err != nil || !tradingDate {
		fmt.Fprintln(stderr, "scheduled diagnostic Paper date is not tradable")
		return 3
	}
	rehearsal, err := diagnosticpaper.Rehearse(ctx, cycleID)
	if err != nil || rehearsal.Status != "passed" || rehearsal.FinalPosition != 0 || !rehearsal.Reconciled {
		fmt.Fprintln(stderr, "scheduled diagnostic Paper rehearsal failed closed")
		return 1
	}
	assessmentPayload, err := json.Marshal(map[string]any{
		"diagnostic_assessment_schema_version": 1,
		"cycle_id":                             cycleID, "purpose": diagnosticpaper.ScheduledPurpose,
		"rehearsal": "passed", "side": string(diagnosticpaper.Buy), "quantity": 1,
		"broker_effect": "none", "live_effect": "none", "task_context_sha256": taskContextSHA,
		"operational_release_id": taskContext.OperationalReleaseID, "exact_image_digest": taskContext.ExactImageDigest,
		"start_ledger_sha256": taskContext.StartLedgerSHA256, "automation_gate_sha256": taskContext.AutomationGateSHA256,
		"control_plane_confirmation_sha256": taskContext.ControlPlaneSHA256,
	})
	if err != nil {
		fmt.Fprintln(stderr, "scheduled diagnostic Paper assessment failed")
		return 1
	}
	assessmentDigest := sha256.Sum256(assessmentPayload)
	assessmentSHA := hex.EncodeToString(assessmentDigest[:])
	_, requestJSON, err := diagnosticpaper.NewScheduledSubmission(cycleID, assessmentSHA, taskContextSHA, taskContext.OperationalReleaseID, taskContext.ExactImageDigest, taskContext.StartLedgerSHA256, taskContext.AutomationGateSHA256, taskContext.ControlPlaneSHA256)
	if err != nil {
		fmt.Fprintln(stderr, "scheduled diagnostic Paper request failed")
		return 1
	}
	operationalCycle, err := store.OpenDiagnosticCycle(ctx, opsruntime.CycleInput{ReleaseID: taskContext.OperationalReleaseID, TradingDate: now.Format(time.DateOnly), At: now})
	if err != nil {
		fmt.Fprintln(stderr, "scheduled diagnostic Paper Operational Release is unavailable")
		return 1
	}
	claim, err := store.Claim(ctx, opsruntime.ClaimInput{
		CycleID: operationalCycle.CycleID, ScheduleID: "one-time-aws-diagnostic-paper", Claimant: "aws-systemd",
		Attempt: 1, ScheduledAt: time.Date(now.Year(), now.Month(), now.Day(), 8, 45, 0, 0, now.Location()), At: now, Lease: 15 * time.Minute,
	})
	if err != nil || claim.Token == "" {
		fmt.Fprintln(stderr, "scheduled diagnostic Paper claim is unavailable")
		return 1
	}
	if err = store.RecordDiagnosticPaperAssessment(ctx, opsruntime.DiagnosticPaperAssessment{CycleID: cycleID, SHA256: assessmentSHA, Payload: assessmentPayload, At: now}); err != nil {
		if errors.Is(err, opsruntime.ErrDiagnosticPaperExpired) {
			fmt.Fprintln(stderr, "diagnostic Paper has already completed")
			return 4
		}
		fmt.Fprintln(stderr, err)
		return 1
	}
	if err = store.SubmitDiagnosticPaper(ctx, opsruntime.DiagnosticPaperSubmission{CycleID: cycleID, RequestJSON: requestJSON, At: now}); err != nil {
		if errors.Is(err, opsruntime.ErrDiagnosticPaperExpired) {
			fmt.Fprintln(stderr, "diagnostic Paper has already completed")
			return 4
		}
		fmt.Fprintln(stderr, err)
		return 1
	}
	result := map[string]any{
		"status": "submitted", "cycle_id": cycleID, "rehearsal": "passed",
		"side": "Buy", "quantity": 1, "strategy_signal_used": false,
		"simulation": true, "live_effect": "none",
	}
	if err = json.NewEncoder(stdout).Encode(result); err != nil {
		fmt.Fprintln(stderr, err)
		return 1
	}
	return 0
}

func diagnosticPaperStatus(ctx context.Context, environment, dbPath, cycleID string, stdout, stderr io.Writer) int {
	if environment != "operational" || dbPath == "" || cycleID == "" {
		fmt.Fprintln(stderr, "diagnostic Paper status request is invalid")
		return 2
	}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 1
	}
	defer store.Close()
	work, err := store.DiagnosticPaperStatus(ctx, cycleID)
	if errors.Is(err, opsruntime.ErrNoPendingDiagnosticPaper) {
		_ = json.NewEncoder(stdout).Encode(map[string]any{"status": "missing", "cycle_id": cycleID})
		return 3
	}
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 1
	}
	_ = json.NewEncoder(stdout).Encode(map[string]any{"status": work.State, "cycle_id": work.CycleID, "details": work.Details, "updated_at": work.UpdatedAt.Format(time.RFC3339Nano), "simulation": true, "live_effect": "none"})
	return 0
}
