package main

import (
	"bytes"
	"context"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/dashboard"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func TestReadAPIChildInheritsNoSecrets(t *testing.T) {
	for _, key := range []string{"SHIOAJI_API_KEY", "SHIOAJI_SECRET_KEY", "FINMIND_TOKEN"} {
		t.Setenv(key, "PRIVATE_VALUE")
	}
	t.Setenv("AIQL_DB_PATH", "/var/lib/aiql/runtime.sqlite3")
	env := strings.Join(readAPIEnvironment(), "\n")
	if strings.Contains(env, "PRIVATE_VALUE") || !strings.Contains(env, "AIQL_DB_PATH=/var/lib/aiql/runtime.sqlite3") || !strings.Contains(env, "GOMEMLIMIT=192MiB") || !strings.Contains(env, "GOMAXPROCS=1") {
		t.Fatalf("read API environment:\n%s", env)
	}
}

func TestReadAPIRefusesWithoutConfigurationOrMemoryPriority(t *testing.T) {
	var stderr bytes.Buffer
	for _, args := range [][]string{
		{"--environment", "live", "--db", "x", "--repository-root", "r", "--socket", "s"},
		{"--environment", "paper", "--db", "x", "--repository-root", "r"},
		{"--environment", "paper", "--repository-root", "r", "--socket", "s"},
	} {
		t.Setenv("AIQL_DB_PATH", "")
		if code := runReadAPI(args, &stderr); code != 2 {
			t.Fatalf("%v exit=%d", args, code)
		}
	}
	previous := readAPIOOMScorePath
	readAPIOOMScorePath = filepath.Join(t.TempDir(), "missing", "oom_score_adj")
	defer func() { readAPIOOMScorePath = previous }()
	if code := runReadAPI([]string{"--environment", "paper", "--db", "x", "--repository-root", "r", "--socket", "s"}, &stderr); code != 1 {
		t.Fatalf("unwritable memory priority exit=%d", code)
	}
}

type lockedBuffer struct {
	mu sync.Mutex
	b  bytes.Buffer
}

func (l *lockedBuffer) Write(p []byte) (int, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.b.Write(p)
}

func (l *lockedBuffer) String() string {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.b.String()
}

// A read API that stops is restarted; serve itself is never stopped by it.
func TestReadAPISupervisorRestartsTheChild(t *testing.T) {
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	previous := readAPIRestartMin
	readAPIRestartMin = 10 * time.Millisecond
	defer func() { readAPIRestartMin = previous }()
	ctx, cancel := context.WithCancel(context.Background())
	var log lockedBuffer
	done := make(chan struct{})
	go func() {
		superviseReadAPI(ctx, executable, []string{"-test.run=^$"}, &log)
		close(done)
	}()
	deadline := time.Now().Add(20 * time.Second)
	for strings.Count(log.String(), "restarting") < 2 {
		if time.Now().After(deadline) {
			t.Fatalf("no restarts: %s", log.String())
		}
		time.Sleep(10 * time.Millisecond)
	}
	cancel()
	select {
	case <-done:
	case <-time.After(15 * time.Second):
		t.Fatal("supervisor did not stop with serve")
	}
}

// TestReadAPIChild runs runReadAPI as a separate process for the test below.
func TestReadAPIChild(t *testing.T) {
	args := os.Getenv("AIQL_READ_API_CHILD_ARGS")
	if args == "" {
		t.Skip("helper process")
	}
	readAPIOOMScorePath = os.Getenv("AIQL_READ_API_CHILD_OOM")
	os.Exit(runReadAPI(strings.Split(args, "\n"), os.Stderr))
}

// The child the supervisor starts serves the Runtime store on its socket and
// yields memory first.
func TestReadAPIProcessServesTheStore(t *testing.T) {
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	root, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	directory, err := os.MkdirTemp("", "aiql-read-api-")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(directory)
	db := filepath.Join(directory, "runtime.sqlite3")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: db})
	if err != nil {
		t.Fatal(err)
	}
	store.Close()
	socket, oom := filepath.Join(directory, "dashboard.sock"), filepath.Join(directory, "oom_score_adj")
	// Stands in for /proc/self/oom_score_adj, which always exists.
	if err = os.WriteFile(oom, []byte("0\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()
	command := exec.CommandContext(ctx, executable, "-test.run=^TestReadAPIChild$")
	command.Env = append(os.Environ(), "AIQL_READ_API_CHILD_OOM="+oom, "AIQL_READ_API_CHILD_ARGS="+strings.Join([]string{"--environment", "paper", "--db", db, "--repository-root", root, "--socket", socket}, "\n"))
	var log lockedBuffer
	command.Stdout, command.Stderr = &log, &log
	if err = command.Start(); err != nil {
		t.Fatal(err)
	}
	defer func() {
		_ = command.Process.Signal(syscall.SIGTERM)
		_ = command.Wait()
	}()
	remote, err := dashboard.NewRemoteReadAPI(socket, dashboard.ModePaper, "")
	if err != nil {
		t.Fatal(err)
	}
	for !remote.DataSourceAvailable(ctx) {
		if ctx.Err() != nil {
			t.Fatalf("read API never served: %s", log.String())
		}
		time.Sleep(50 * time.Millisecond)
	}
	if raw, err := os.ReadFile(oom); err != nil || string(raw) != "1000\n" {
		t.Fatalf("memory priority=%q %v", raw, err)
	}
	recorder := httptest.NewRecorder()
	remote.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, "/status", nil))
	if recorder.Code != http.StatusOK {
		t.Fatalf("status %d %s", recorder.Code, recorder.Body.Bytes())
	}
}
