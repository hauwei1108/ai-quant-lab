package main

import (
	"context"
	"encoding/base64"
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
)

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }

func run(arguments []string, stdout, stderr io.Writer) int {
	if len(arguments) == 0 {
		fmt.Fprintln(stderr, "usage: quant-cloud-runtime serve|check|observe-diagnostic-paper|submit-diagnostic-paper|diagnostic-paper-status --environment development|operational --db PATH")
		return 2
	}
	command := arguments[0]
	flags := flag.NewFlagSet(command, flag.ContinueOnError)
	flags.SetOutput(stderr)
	environment := flags.String("environment", "", "development or operational")
	dbPath := flags.String("db", "", "canonical SQLite path")
	healthPath := flags.String("health", "/run/aiql/health.json", "ephemeral health path")
	initializeIfMissing := flags.Bool("initialize-if-missing", false, "create the canonical SQLite store on explicit first boot")
	requestBase64 := flags.String("request", "", "base64url diagnostic Paper submission")
	cycleID := flags.String("cycle-id", "", "diagnostic Paper cycle id")
	if err := flags.Parse(arguments[1:]); err != nil || flags.NArg() != 0 {
		return 2
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if command == "submit-diagnostic-paper" {
		return submitDiagnosticPaper(ctx, *environment, *dbPath, *requestBase64, stdout, stderr)
	}
	if command == "observe-diagnostic-paper" {
		return observeDiagnosticPaper(ctx, *environment, *dbPath, *cycleID, stdout, stderr)
	}
	if command == "diagnostic-paper-status" {
		return diagnosticPaperStatus(ctx, *environment, *dbPath, *cycleID, stdout, stderr)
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
		fmt.Fprintln(stderr, "command must be serve, check, observe-diagnostic-paper, submit-diagnostic-paper, or diagnostic-paper-status")
		return 2
	}
}

func submitDiagnosticPaper(ctx context.Context, environment, dbPath, encoded string, stdout, stderr io.Writer) int {
	if environment != "operational" || len(encoded) == 0 || len(encoded) > 32<<10 || dbPath == "" {
		fmt.Fprintln(stderr, "bounded diagnostic Paper submission is unavailable")
		return 2
	}
	raw, err := base64.RawURLEncoding.DecodeString(encoded)
	if err != nil {
		fmt.Fprintln(stderr, "diagnostic Paper request is invalid")
		return 2
	}
	submission, err := diagnosticpaper.DecodeSubmission(raw)
	if err != nil {
		fmt.Fprintln(stderr, "diagnostic Paper request is invalid")
		return 2
	}
	if err = diagnosticpaper.VerifyCatalog(os.Getenv("AIQL_REPOSITORY_ROOT"), submission); err != nil {
		fmt.Fprintln(stderr, "diagnostic Paper strategy catalog identity is invalid")
		return 2
	}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 1
	}
	defer store.Close()
	assessment, err := store.LatestDiagnosticPaperAssessment(ctx, submission.CycleID)
	age := time.Since(assessment.At)
	if err != nil || assessment.SHA256 != submission.AssessmentSHA256 || age < 0 || age > 5*time.Minute {
		fmt.Fprintln(stderr, "diagnostic Paper assessment is missing or changed")
		return 1
	}
	err = store.SubmitDiagnosticPaper(ctx, opsruntime.DiagnosticPaperSubmission{CycleID: submission.CycleID, RequestJSON: raw, At: time.Now()})
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 1
	}
	_ = json.NewEncoder(stdout).Encode(map[string]any{"status": "accepted", "cycle_id": submission.CycleID, "simulation": true, "live_effect": "none", "max_contracts": 1})
	return 0
}

func observeDiagnosticPaper(ctx context.Context, environment, dbPath, cycleID string, stdout, stderr io.Writer) int {
	if environment != "operational" || dbPath == "" || cycleID == "" {
		fmt.Fprintln(stderr, "diagnostic Paper observation is unavailable")
		return 2
	}
	root := os.Getenv("AIQL_REPOSITORY_ROOT")
	observation, raw, digest, err := diagnosticpaper.Observe(ctx, diagnosticpaper.ObservationConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(root, "workspace"), CycleID: cycleID})
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 1
	}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 1
	}
	defer store.Close()
	if err = store.RecordDiagnosticPaperAssessment(ctx, opsruntime.DiagnosticPaperAssessment{CycleID: cycleID, SHA256: digest, Payload: raw, At: time.Now()}); err != nil {
		fmt.Fprintln(stderr, err)
		return 1
	}
	_ = json.NewEncoder(stdout).Encode(map[string]any{"status": "ok", "assessment_sha256": digest, "observation": observation, "simulation": true, "live_effect": "none"})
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
