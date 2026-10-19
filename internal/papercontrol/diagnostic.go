package papercontrol

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"time"
)

var diagnosticToken = regexp.MustCompile(`^[a-z][a-z0-9_.-]{0,127}$`)

// DiagnosticSink feeds the existing bounded spool. It has no trading locks,
// authority, raw provider output or error return to the caller.
func DiagnosticSink(cfg Config) func(Event) {
	return func(event Event) {
		defer func() { _ = recover() }()
		if cfg.Runner == nil || event.Status != "failed" || !diagnosticToken.MatchString(event.Stage) || !diagnosticToken.MatchString(event.ErrorCode) || event.At.IsZero() {
			return
		}
		details := recoveryFailureDetails(recoveryObject(event.Details))
		if code, ok := recoveryInt(event.Details["tool_exit_code"]); ok && code >= 0 && code <= 255 {
			details["tool_exit_code"] = code
		}
		event.Details = details
		raw, err := json.Marshal(event)
		if err != nil || len(raw) > 4096 {
			return
		}
		ctx, cancel := context.WithTimeout(context.Background(), 400*time.Millisecond)
		defer cancel()
		_, _ = cfg.Runner.Run(ctx, Command{Name: "/usr/bin/python3", Args: []string{"-B", "/usr/local/bin/market_input_diagnostics.py", "record-control"}, Input: raw, Env: []string{"AIQL_AGENT_PAPER_LOG_SPOOL_DIR=" + filepath.Join(cfg.StateDir, "agent-paper-log-spool")}, ExtraFiles: []*os.File{}, Timeout: 400 * time.Millisecond})
	}
}
