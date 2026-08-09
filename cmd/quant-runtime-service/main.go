// quant-runtime-service 只是離線候選 Host；它執行一份有限 Manifest，
// 永不安裝 Windows Service 或正式排程。
package main

import (
	"context"
	"errors"
	"os"
	"os/signal"
	"syscall"

	"github.com/hauwei1108/ai-quant-lab/internal/runtimehost"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimetask"
)

func main() { os.Exit(run(os.Args[1:])) }

func run(arguments []string) int {
	manifestPath, dbPath, ok := parseArguments(arguments)
	if !ok {
		return 2
	}
	root, err := os.Getwd()
	if err != nil {
		return 1
	}
	task, err := runtimetask.New(runtimetask.Config{ManifestPath: manifestPath, DBPath: dbPath, RepositoryRoot: root})
	if err != nil {
		return 1
	}
	host, err := runtimehost.New(task)
	if err != nil {
		return 1
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if err = host.Start(ctx); err != nil {
		return 1
	}
	if err = host.Wait(ctx); err == nil {
		return 0
	}
	if errors.Is(err, context.Canceled) {
		_ = host.Stop(context.Background())
		return 0
	}
	return 1
}

func parseArguments(arguments []string) (manifestPath, dbPath string, ok bool) {
	if len(arguments) != 4 || arguments[0] != "--manifest" || arguments[1] == "" || arguments[2] != "--db" || arguments[3] == "" {
		return "", "", false
	}
	return arguments[1], arguments[3], true
}
