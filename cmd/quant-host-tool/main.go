package main

import (
	"context"
	"flag"
	"fmt"
	"os"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
)

func main() { os.Exit(run()) }

func run() int {
	flags := flag.NewFlagSet("quant-host-tool", flag.ContinueOnError)
	flags.SetOutput(os.Stderr)
	defaultSocket := os.Getenv("AIQL_HOST_TOOL_SOCKET")
	if defaultSocket == "" {
		defaultSocket = "/run/aiql-broker/broker.sock"
	}
	socket := flags.String("socket", defaultSocket, "host Broker Tool Unix socket")
	requestValue := flags.String("request", "", "base64url-encoded host Tool request")
	if err := flags.Parse(os.Args[1:]); err != nil {
		return 2
	}
	arguments := flags.Args()
	var tool string
	var toolArguments []string
	if *requestValue != "" {
		if len(arguments) != 0 {
			fmt.Fprintln(os.Stderr, "--request does not accept positional arguments")
			return 2
		}
		request, err := hosttool.Decode(*requestValue)
		if err != nil {
			fmt.Fprintln(os.Stderr, "host Tool request is invalid")
			return 2
		}
		tool, toolArguments = request.Tool, request.Arguments
	} else if len(arguments) < 2 {
		fmt.Fprintln(os.Stderr, "usage: quant-host-tool [--socket PATH] TOOL COMMAND [ARG ...]")
		return 2
	} else {
		tool, toolArguments = arguments[0], arguments[1:]
	}
	client, err := hosttool.New(*socket)
	if err != nil {
		fmt.Fprintln(os.Stderr, "host tool client configuration is invalid")
		return 2
	}
	ctx, cancel := context.WithTimeout(context.Background(), 180*time.Second)
	defer cancel()
	result, err := client.Run(ctx, tool, toolArguments...)
	if err != nil {
		fmt.Fprintln(os.Stderr, "host Broker Tool gateway is unavailable")
		return 1
	}
	_, _ = os.Stdout.Write(result.Stdout)
	_, _ = os.Stderr.Write(result.Stderr)
	return result.ExitCode
}
