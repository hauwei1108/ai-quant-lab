package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/dashboard"
)

// The Dashboard read model runs here, beside its store, and answers over a
// Unix socket (workspace/plans/2026-10-27-storage-single-owner.md). It runs
// as its own child process of serve so that memory it uses never takes a
// trading process with it: it volunteers to be the first process the kernel
// reclaims (oom_score_adj 1000), has its own soft memory limit and one CPU,
// and inherits none of the container's secrets.

const (
	readAPIMemoryLimit = "192MiB"
	readAPIRestartMax  = time.Minute
	// readAPIStable is how long a run must last before a restart starts again
	// from the shortest delay.
	readAPIStable = 5 * time.Minute
)

var (
	readAPIRestartMin   = 5 * time.Second
	readAPIOOMScorePath = "/proc/self/oom_score_adj"
)

func runReadAPI(arguments []string, stderr io.Writer) int {
	flags := flag.NewFlagSet("read-api", flag.ContinueOnError)
	flags.SetOutput(stderr)
	environment := flags.String("environment", "", "paper")
	dbPath := flags.String("db", os.Getenv("AIQL_DB_PATH"), "canonical Runtime SQLite path")
	operationLogPath := flags.String("operation-log-db", os.Getenv("AIQL_OPERATION_LOG_DB"), "Operation Log SQLite path")
	repositoryRoot := flags.String("repository-root", os.Getenv("AIQL_REPOSITORY_ROOT"), "repository root of the running image")
	socket := flags.String("socket", "", "Unix socket the Dashboard connects to")
	if err := flags.Parse(arguments); err != nil || flags.NArg() != 0 {
		return 2
	}
	if *environment != "paper" || strings.TrimSpace(*dbPath) == "" || strings.TrimSpace(*repositoryRoot) == "" || strings.TrimSpace(*socket) == "" {
		fmt.Fprintln(stderr, "read API configuration is invalid")
		return 2
	}
	if *operationLogPath == "" {
		*operationLogPath = filepath.Join(filepath.Dir(*dbPath), "operation-log.sqlite3")
	}
	if err := raiseReadAPIOOMScore(); err != nil {
		fmt.Fprintln(stderr, "read API could not lower its own memory priority")
		return 1
	}
	reader, err := dashboard.NewLazyReader(dashboard.Config{Mode: dashboard.ModePaper, RuntimeDBPath: *dbPath, OperationLogDBPath: *operationLogPath, RepositoryRoot: *repositoryRoot}, 15*time.Second, stderr)
	if err != nil {
		fmt.Fprintln(stderr, "read API configuration is invalid")
		return 2
	}
	defer reader.Close()
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	reader.DataSourceAvailable(ctx)
	if err = dashboard.ServeReadAPI(ctx, *socket, dashboard.NewReadAPI(reader)); err != nil {
		fmt.Fprintln(stderr, "read API stopped:", err)
		return 1
	}
	return 0
}

// raiseReadAPIOOMScore writes the process's own oom_score_adj; the file
// always exists under /proc, so it is never created.
func raiseReadAPIOOMScore() error {
	file, err := os.OpenFile(readAPIOOMScorePath, os.O_WRONLY, 0)
	if err != nil {
		return err
	}
	if _, err = file.WriteString("1000\n"); err != nil {
		file.Close()
		return err
	}
	return file.Close()
}

// superviseReadAPI keeps the read API child running until ctx ends. It never
// fails serve: without it only the Dashboard is unavailable.
func superviseReadAPI(ctx context.Context, executable string, args []string, stderr io.Writer) {
	delay := readAPIRestartMin
	for ctx.Err() == nil {
		command := exec.CommandContext(ctx, executable, args...)
		command.Env = readAPIEnvironment()
		command.Stdout, command.Stderr = stderr, stderr
		command.Cancel = func() error { return command.Process.Signal(syscall.SIGTERM) }
		command.WaitDelay = 10 * time.Second
		started := time.Now()
		err := command.Run()
		if ctx.Err() != nil {
			return
		}
		if time.Since(started) >= readAPIStable {
			delay = readAPIRestartMin
		}
		var exit *exec.ExitError
		if errors.As(err, &exit) {
			fmt.Fprintf(stderr, "read API exited (%d); restarting in %s\n", exit.ExitCode(), delay)
		} else {
			fmt.Fprintf(stderr, "read API stopped; restarting in %s\n", delay)
		}
		timer := time.NewTimer(delay)
		select {
		case <-ctx.Done():
			timer.Stop()
			return
		case <-timer.C:
		}
		delay = min(2*delay, readAPIRestartMax)
	}
}

// readAPIEnvironment passes only what the read model needs: never the Broker
// or data-vendor secrets the entrypoint exported for serve.
func readAPIEnvironment() []string {
	env := []string{"GOMEMLIMIT=" + readAPIMemoryLimit, "GOMAXPROCS=1"}
	for _, key := range []string{"PATH", "HOME", "TZ", "AIQL_DB_PATH", "AIQL_OPERATION_LOG_DB", "AIQL_REPOSITORY_ROOT", "AIQL_IMAGE_DIGEST"} {
		if value, ok := os.LookupEnv(key); ok {
			env = append(env, key+"="+value)
		}
	}
	return env
}
