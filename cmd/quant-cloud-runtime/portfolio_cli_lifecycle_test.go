package main

import (
	"bufio"
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/dashboard"
	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
)

type portfolioCLIProbe struct {
	Root, Source, Python, State, Program, Selection, Signal, Image, Day, Session, Reason, Action string
	NotificationOperation, NotificationComponent, NotificationStatus                             string
	At                                                                                           time.Time
	RuntimeArguments                                                                             []string
	RuntimeInput                                                                                 []byte
}

// This helper runs only in a separate test process with a private fixture.
// Production CLI parsing, logging, Broker socket transport and SQLite remain
// real. Only market values and the external SDK are synthetic.
func TestPortfolioLifecycleCLIChild(t *testing.T) {
	path := os.Getenv("AIQL_LIFECYCLE_CLI_CONFIG")
	if path == "" {
		return
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var p portfolioCLIProbe
	if json.Unmarshal(raw, &p) != nil {
		t.Fatal("invalid private CLI fixture")
	}
	rel, err := filepath.Rel(os.TempDir(), p.Root)
	if err != nil || rel == "." || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) || !(strings.HasPrefix(p.Image, "example.invalid/runtime@sha256:") || strings.HasPrefix(p.Image, "000000000000.dkr.ecr.ap-east-2.amazonaws.com/qa@sha256:")) {
		t.Fatal("CLI helper requires a private synthetic fixture")
	}
	allowed := map[string]bool{"open": true, "open-daily": true, "recover": true, "reconcile": true, "poll-risk": true, "close-day": true, "close-all": true, "close-session": true, "notification": true}
	if !allowed[p.Action] && p.Action != "host-joined-runtime" {
		t.Fatal("invalid fixture action")
	}
	if p.Action == "host-joined-runtime" {
		if os.Getenv("AIQL_PRIVATE_SYSTEMD_TEST") != "1" || len(p.RuntimeArguments) < 2 || !(p.RuntimeArguments[0] == "paper-control" || p.RuntimeArguments[0] == "paper-day" || p.RuntimeArguments[0] == "paper-portfolio") {
			t.Fatal("private Host Runtime bridge requires an explicit isolated test")
		}
		for _, argument := range p.RuntimeArguments {
			if strings.HasPrefix(argument, "/") {
				relative, pathErr := filepath.Rel(p.Root, filepath.Clean(argument))
				if pathErr != nil || relative == ".." || strings.HasPrefix(relative, ".."+string(filepath.Separator)) {
					t.Fatal("Runtime bridge path escapes private fixture")
				}
			}
		}
	}
	if err := os.Chdir(p.Source); err != nil {
		t.Fatal(err)
	}
	f := &lifecycleFixture{root: p.Root, source: p.Source, python: p.Python, statePath: p.State, at: p.At, ctx: context.Background()}
	socketRoot, err := os.MkdirTemp("", "pc-")
	if err != nil {
		t.Fatal(err)
	}
	listener, err := net.Listen("unix", filepath.Join(socketRoot, "b.sock"))
	if err != nil {
		os.RemoveAll(socketRoot)
		t.Fatal(err)
	}
	if err = os.Setenv("AIQL_HOST_TOOL_SOCKET", listener.Addr().String()); err != nil {
		t.Fatal(err)
	}
	go func() {
		for {
			connection, acceptErr := listener.Accept()
			if acceptErr != nil {
				return
			}
			var request hosttool.Request
			decodeErr := json.NewDecoder(bufio.NewReader(connection)).Decode(&request)
			response := hosttool.Response{SchemaVersion: 1, ExitCode: 1}
			if decodeErr == nil && request.Tool == "broker" {
				result, runErr := f.Run(context.Background(), request.Tool, request.Arguments...)
				if runErr == nil {
					response.ExitCode, response.Stdout = result.ExitCode, string(result.Stdout)
				}
			}
			if decodeErr == nil && request.Tool == "market" && len(request.Arguments) > 0 && request.Arguments[0] == "opening-observation" {
				value := map[string]any{"schema_version": "1", "tool": "market", "command": "opening-observation", "status": "ok", "data": map[string]any{"read_only": true, "account_queries": false, "order_effect": "none", "completed": true, "delivery_month": "202610", "open": 44990, "close": 45000, "observed_at": p.At.Add(-time.Minute).Format(time.RFC3339Nano), "evaluated_at": p.At.Format(time.RFC3339Nano)}}
				encoded, _ := json.Marshal(value)
				response.ExitCode, response.Stdout = 0, string(encoded)
			}
			_ = json.NewEncoder(connection).Encode(response)
			_ = connection.Close()
		}
	}()
	runtimeNow = func() time.Time { return p.At }
	args := []string{"paper-portfolio", p.Action, "--environment", "paper", "--repository-root", p.Root, "--db", filepath.Join(p.Root, "runtime.sqlite3"), "--operation-log-db", filepath.Join(p.Root, "operation-log.sqlite3"), "--task-context", p.Program, "--trading-date", p.Day}
	if p.Action == "open" {
		args = append(args, "--portfolio-signal", p.Signal)
	}
	if p.Action == "open-daily" {
		args = append(args, "--selection-context", p.Selection)
	}
	if p.Action == "close-day" || p.Action == "close-all" || p.Action == "close-session" || p.Action == "poll-risk" {
		args = append(args, "--session", p.Session)
	}
	if p.Action == "close-day" {
		args = append(args, "--close-reason", p.Reason)
	}
	if p.Action == "notification" {
		args = []string{"paper-day", "notification", "--environment", "paper", "--db", filepath.Join(p.Root, "runtime.sqlite3"), "--operation-log-db", filepath.Join(p.Root, "operation-log.sqlite3"), "--notification-operation", p.NotificationOperation, "--notification-component", p.NotificationComponent, "--notification-status", p.NotificationStatus}
	}
	if p.Action == "host-joined-runtime" {
		args = p.RuntimeArguments
	}
	code := runWithInput(args, bytes.NewReader(p.RuntimeInput), os.Stdout, os.Stderr)
	_ = listener.Close()
	_ = os.RemoveAll(socketRoot)
	os.Exit(code)
}

func (f *lifecycleFixture) cliCommand(t *testing.T, action string) *exec.Cmd {
	t.Helper()
	p := portfolioCLIProbe{Root: f.root, Source: f.source, Python: f.python, State: f.statePath, Program: f.config.ProgramContextPath, Selection: f.config.SelectionContextPath, Signal: f.config.SignalPath, Image: f.config.RunningImageDigest, Day: f.config.TradingDate, Session: f.config.Session, Reason: f.config.CloseReason, Action: action, At: f.at}
	path := filepath.Join(f.root, "cli-"+action+".json")
	writeCommandJSON(t, path, p)
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	t.Cleanup(cancel)
	command := exec.CommandContext(ctx, os.Args[0], "-test.run=^TestPortfolioLifecycleCLIChild$")
	for _, key := range []string{"PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR"} {
		if value := os.Getenv(key); value != "" {
			command.Env = append(command.Env, key+"="+value)
		}
	}
	command.Env = append(command.Env, "AIQL_LIFECYCLE_CLI_CONFIG="+path, "AIQL_IMAGE_DIGEST="+p.Image, "PYTHONUTF8=1", "PYTHONDONTWRITEBYTECODE=1")
	return command
}

func (f *lifecycleFixture) cli(t *testing.T, action string, wantExit int) {
	t.Helper()
	output, err := f.cliCommand(t, action).CombinedOutput()
	actual := 0
	if err != nil {
		if terminal, ok := err.(*exec.ExitError); ok {
			actual = terminal.ExitCode()
		} else {
			t.Fatal(err)
		}
	}
	if actual != wantExit {
		t.Fatalf("real CLI %s exit=%d wanted=%d output=%s", action, actual, wantExit, output)
	}
	f.steps = append(f.steps, map[string]string{"step": "cli_" + action, "status": "passed"})
}

func (f *lifecycleFixture) failLedgerWrite(t *testing.T, reason string) func() {
	t.Helper()
	if reason != "authorized_order_intent" && reason != "confirmed_open" {
		t.Fatal("invalid fault boundary")
	}
	db, err := sql.Open("sqlite", f.config.DBPath)
	if err != nil {
		t.Fatal(err)
	}
	_, err = db.Exec("CREATE TRIGGER private_ledger_fault BEFORE INSERT ON runtime_events WHEN NEW.event_type='paper.portfolio_ledger' AND json_extract(NEW.payload_json,'$.reason')='" + reason + "' BEGIN SELECT RAISE(ABORT,'isolated ledger fault'); END")
	db.Close()
	if err != nil {
		t.Fatal(err)
	}
	return func() {
		db, err := sql.Open("sqlite", f.config.DBPath)
		if err != nil {
			t.Fatal(err)
		}
		_, err = db.Exec("DROP TRIGGER private_ledger_fault")
		db.Close()
		if err != nil {
			t.Fatal(err)
		}
	}
}

func (f *lifecycleFixture) assertDashboardFault(t *testing.T, stage string, flat bool) {
	t.Helper()
	r, err := dashboard.Open(context.Background(), dashboard.Config{Mode: dashboard.ModePaper, RuntimeDBPath: f.config.DBPath, OperationLogDBPath: filepath.Join(f.root, "operation-log.sqlite3"), Now: func() time.Time { return f.at }, RepositoryRoot: f.root})
	if err != nil {
		t.Fatal(err)
	}
	defer r.Close()
	today, err := r.Today(context.Background(), f.config.TradingDate)
	if err != nil {
		t.Fatal(err)
	}
	if !flat && today.Status != nil && *today.Status == dashboard.StatusCompleted {
		t.Fatal("Dashboard called a failed pending lifecycle completed")
	}
	if flat && (today.Position.Contracts == nil || *today.Position.Contracts != 0 || !today.Position.Verified) {
		t.Fatalf("Dashboard does not reflect the reconciled flat ledger: %+v", today.Position)
	}
	timeline, err := r.Timeline(context.Background(), f.config.TradingDate)
	if err != nil {
		t.Fatal(err)
	}
	found := false
	for _, event := range timeline.Events {
		found = found || event.OriginalStage == "paper-portfolio."+stage && event.Status == "failed"
	}
	if !found {
		t.Fatalf("same CLI failure missing from Dashboard timeline: %+v", timeline.Events)
	}
}

func TestPortfolioCLIWriteFailureAndRestartKeepExecutionOwnership(t *testing.T) {
	for _, reason := range []string{"authorized_order_intent", "confirmed_open"} {
		t.Run(reason, func(t *testing.T) {
			f := newLifecycleFixture(t, agentpaperexecution.Buy)
			f.writeFailureRestart(t, reason)
		})
	}
}

func (f *lifecycleFixture) writeFailureRestart(t *testing.T, reason string) {
	removeFault := f.failLedgerWrite(t, reason)
	f.cli(t, "open", 1)
	ledger := f.ledger(t)
	if reason == "authorized_order_intent" {
		if f.submissions() != 0 || ledger.Pending != nil {
			t.Fatal("failed intent reached Broker")
		}
	} else {
		if f.submissions() != 1 || ledger.Pending == nil || f.state()["net"] != float64(1) {
			t.Fatal("post-fill write failure lost durable ownership")
		}
	}
	f.assertDashboardFault(t, "open", false)
	removeFault()
	f.clock(8, 48)
	if reason == "authorized_order_intent" {
		f.cli(t, "open", 0)
	} else {
		f.cli(t, "recover", 0)
	}
	if f.submissions() != 1 || f.ledger(t).Pending != nil || f.ledger(t).State.Book().Day == nil {
		t.Fatal("new process resent entry or lost the held lane")
	}
	f.clock(13, 43)
	f.cli(t, "close-day", 0)
	f.clock(13, 44)
	f.config.CloseReason = "safety_flatten"
	f.cli(t, "close-day", 0)
	f.cli(t, "reconcile", 0)
	f.clock(13, 45)
	f.cli(t, "close-session", 0)
	if f.submissions() != 2 || f.ledger(t).State.LastCountedTradingDate != f.config.TradingDate {
		t.Fatal("recovered CLI cycle did not complete exactly once")
	}
	f.assertDashboardFault(t, "open", true)
}
