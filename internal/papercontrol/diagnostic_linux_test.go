//go:build linux

package papercontrol

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestDiagnosticCauseTravelsFromGoRecoveryThroughRealPythonSpool(t *testing.T) {
	f := newRecoveryFixture(t)
	f.brokerFailure = &Failure{Code: "broker_snapshot_failed", Details: map[string]any{"failure_stage": "orders_refresh", "failure_kind": "maintenance", "exception_type": "SystemMaintenance", "elapsed_ms": 5000, "provider_code": 503, "message": "PRIVATE_TRACE"}}
	root := os.Getenv("AIQL_VALIDATION_REPOSITORY_ROOT")
	if root == "" {
		root, _ = filepath.Abs("../..")
	}
	state := t.TempDir()
	f.r.cfg.Emit = DiagnosticSink(Config{StateDir: state, Runner: recoveryTestRunner(func(ctx context.Context, cmd Command) (CommandResult, error) {
		if len(cmd.Args) != 3 || cmd.Args[1] != "/usr/local/bin/market_input_diagnostics.py" {
			t.Fatal("unexpected diagnostic capability")
		}
		cmd.Args[1] = filepath.Join(root, "deploy/host/market_input_diagnostics.py")
		return (ExecRunner{}).Run(ctx, cmd)
	})})
	if _, err := f.r.Inspect(context.Background()); err == nil {
		t.Fatal("expected source Broker failure")
	}
	files, err := filepath.Glob(filepath.Join(state, "agent-paper-log-spool/*.json"))
	if err != nil || len(files) == 0 {
		t.Fatal("Go cause never reached durable spool", err)
	}
	for _, path := range files {
		raw, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		var batch []struct {
			Message string `json:"message"`
		}
		if json.Unmarshal(raw, &batch) != nil || len(batch) != 1 {
			t.Fatal("spool contract changed")
		}
		var event struct {
			Details map[string]any `json:"details"`
		}
		if json.Unmarshal([]byte(batch[0].Message), &event) != nil || event.Details["failure_stage"] != "orders_refresh" || event.Details["exception_type"] != "SystemMaintenance" || strings.Contains(string(raw), "PRIVATE_") {
			t.Fatal("finite cause was lost or private output escaped", string(raw))
		}
	}
	f.assertNoToggle()
}
