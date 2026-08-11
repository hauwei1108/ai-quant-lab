package main

import (
	"context"
	"flag"
	"fmt"
	"io"
	"os"
	"os/signal"
	"syscall"

	"github.com/hauwei1108/ai-quant-lab/internal/cloudtool"
)

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }

func run(arguments []string, stdout, stderr io.Writer) int {
	flags := flag.NewFlagSet("quant-cloud-tool", flag.ContinueOnError)
	flags.SetOutput(stderr)
	requestValue := flags.String("request", "", "base64url-encoded tool request")
	if err := flags.Parse(arguments); err != nil || flags.NArg() != 0 {
		return 2
	}
	request, err := cloudtool.Decode(*requestValue)
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 2
	}
	root := os.Getenv("AIQL_REPOSITORY_ROOT")
	if root == "" {
		root = "/opt/aiql"
	}
	runner, err := cloudtool.New(root, "python3")
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 1
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	code, err := runner.Run(ctx, os.Getenv("AIQL_ENVIRONMENT"), request, stdout, stderr)
	if err != nil {
		fmt.Fprintln(stderr, err)
	}
	return code
}
