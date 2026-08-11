package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"os/signal"
	"syscall"

	"github.com/hauwei1108/ai-quant-lab/internal/cloudruntime"
)

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }

func run(arguments []string, stdout, stderr io.Writer) int {
	if len(arguments) == 0 {
		fmt.Fprintln(stderr, "usage: quant-cloud-runtime serve|check --environment development|operational --db PATH [--health PATH]")
		return 2
	}
	command := arguments[0]
	flags := flag.NewFlagSet(command, flag.ContinueOnError)
	flags.SetOutput(stderr)
	environment := flags.String("environment", "", "development or operational")
	dbPath := flags.String("db", "", "canonical SQLite path")
	healthPath := flags.String("health", "/run/aiql/health.json", "ephemeral health path")
	initializeIfMissing := flags.Bool("initialize-if-missing", false, "create the canonical SQLite store on explicit first boot")
	if err := flags.Parse(arguments[1:]); err != nil || flags.NArg() != 0 {
		return 2
	}
	host, err := cloudruntime.New(cloudruntime.Config{Environment: *environment, DBPath: *dbPath, HealthPath: *healthPath, InitializeIfMissing: *initializeIfMissing})
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 2
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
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
		fmt.Fprintln(stderr, "command must be serve or check")
		return 2
	}
}
