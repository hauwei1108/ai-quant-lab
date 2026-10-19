package main

import (
	"context"
	"encoding/json"
	"errors"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontrol"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

type terminalFailWriter struct{}

func (terminalFailWriter) Write([]byte) (int, error) {
	return 0, errors.New("synthetic output unavailable")
}

type terminalOutputRunner func(context.Context, papercontrol.Command) (papercontrol.CommandResult, error)

func (f terminalOutputRunner) Run(ctx context.Context, c papercontrol.Command) (papercontrol.CommandResult, error) {
	return f(ctx, c)
}

type terminalOutputLocker struct{}

func (terminalOutputLocker) Lock(context.Context, string, time.Duration) (papercontrol.Unlock, error) {
	return func() error { return nil }, nil
}
func TestTerminalOutputFailureNeverReportsServiceSuccess(t *testing.T) {
	root := t.TempDir()
	contextPath := filepath.Join(root, "paper/runtime/agent-paper-runtime-context.json")
	if e := os.MkdirAll(filepath.Dir(contextPath), 0700); e != nil {
		t.Fatal(e)
	}
	if e := os.WriteFile(contextPath, []byte("{\"operational_release_id\":\"fixture-release\"}"), 0600); e != nil {
		t.Fatal(e)
	}
	source, e := filepath.Abs("../..")
	if e != nil {
		t.Fatal(e)
	}
	plan, _, e := paperday.LoadDaily(source)
	if e != nil {
		t.Fatal(e)
	}
	now := time.Date(2026, 10, 13, 7, 50, 0, 0, paperday.Taipei())
	body, _ := json.Marshal(map[string]any{"status": "observed", "binding": papercontrol.Binding{ReleaseID: "fixture-release", ContextSHA256: strings.Repeat("a", 64), ProgramSHA256: strings.Repeat("b", 64), ImageDigest: "000000000000.dkr.ecr.ap-east-2.amazonaws.com/runtime@sha256:" + strings.Repeat("c", 64)}, "plan": plan, "work": []any{}, "observed_at": now, "transaction_authority": false, "live_effect": "none"})
	statuses := []string{}
	diagnostics := []papercontrol.Event{}
	cfg := papercontrol.Config{Root: root, StateDir: filepath.Join(root, "host"), Locks: terminalOutputLocker{}, Now: func() time.Time { return now }, Configuration: map[string]string{"INVOCATION_ID": strings.Repeat("d", 32)}}
	cfg.Runner = terminalOutputRunner(func(ctx context.Context, c papercontrol.Command) (papercontrol.CommandResult, error) {
		if c.Name == "docker" {
			if !strings.Contains(strings.Join(c.Args, " "), "paper-control plan") {
				t.Fatal("unexpected Runtime operation", c.Args)
			}
			return papercontrol.CommandResult{Stdout: body}, nil
		}
		if c.Name == "systemd-run" {
			statuses = append(statuses, c.Args[len(c.Args)-1])
			return papercontrol.CommandResult{}, nil
		}
		if c.Name == "/usr/bin/python3" {
			deadline, bounded := ctx.Deadline()
			if strings.Join(c.Args, " ") != "-B /usr/local/bin/market_input_diagnostics.py record-control" || c.Timeout != 400*time.Millisecond || !bounded || time.Until(deadline) > 400*time.Millisecond || c.ExtraFiles == nil || len(c.ExtraFiles) != 0 {
				t.Fatal("terminal diagnostic escaped its fixed bounded capability")
			}
			var event papercontrol.Event
			if json.Unmarshal(c.Input, &event) != nil {
				t.Fatal("invalid diagnostic event")
			}
			diagnostics = append(diagnostics, event)
			return papercontrol.CommandResult{}, nil
		}
		t.Fatalf("unexpected external command %s", c.Name)
		return papercontrol.CommandResult{}, nil
	})
	code := runConfigured(context.Background(), []string{"portfolio-tick"}, cfg, terminalFailWriter{})
	if code != 1 {
		t.Fatalf("expected output failure exit1, got%d", code)
	}
	if len(diagnostics) != 1 || diagnostics[0].Stage != "host.control" || diagnostics[0].Status != "failed" || diagnostics[0].ErrorCode != "control_output_unavailable" {
		t.Fatal("terminal output failure was not preserved in the diagnostic sink", diagnostics)
	}
	for _, status := range statuses {
		if status == "0" {
			t.Fatalf("main exit=%d but capture service statuses=%v", code, statuses)
		}
	}
}
