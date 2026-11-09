package papercontrol

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// The fixed Host capabilities the Go controller serves itself: each is a
// bounded sequence of docker and host commands with public failure codes,
// the Go owner of the retired aiql-paper-tools adapter. No schedule, resume,
// activation, phase selection or trading fallback lives here; the callers
// (Decide, the night work, the rehearsal entries) keep those.

// hostCapability is replaced by tests that isolate a caller's orchestration
// from the capability's own host commands.
var hostCapability = (*Controller).runHostCapability

// hostCapabilities names the Host capabilities the controller serves by name.
// run-model has its own owner (model_process.go) and the candidate
// materializer belongs to the deployment (candidate_daily.go).
var hostCapabilities = map[string]bool{"prepare-input": true, "night-signal": true, "rehearse-night": true, "rehearse-portfolio": true, "rehearse-selector": true, "rehearse-batch": true}

const (
	containerRepository = "/opt/aiql"
	containerWorkspace  = containerRepository + "/workspace"
	containerState      = "/var/lib/aiql"
	runtimeEntrypoint   = containerRepository + "/bin/entrypoint"
	diagnosticsRecorder = "/usr/local/bin/market_input_diagnostics.py"
)

func (c *Controller) runHostCapability(ctx context.Context, name string, args []string) (CommandResult, error) {
	object := func(value recoveryObject, err error) (CommandResult, error) {
		if err != nil {
			result := CommandResult{ExitCode: 1}
			if value != nil {
				result.Stdout = recoveryCanonical(value)
			}
			return result, err
		}
		return CommandResult{Stdout: recoveryCanonical(value)}, nil
	}
	switch name {
	case "prepare-input":
		if len(args) == 3 {
			return object(c.captureInputs(ctx, args[0], args[1], args[2]))
		}
	case "night-signal":
		if len(args) == 2 {
			raw, failure := c.collectNightSignal(ctx, args[0], args[1], "current", "current")
			if failure != nil {
				return CommandResult{ExitCode: 1, Stdout: failure.envelope()}, failure.err
			}
			return CommandResult{Stdout: raw}, nil
		}
	case "rehearse-night":
		if len(args) == 1 {
			return object(c.nightInputRehearsal(ctx, args[0]))
		}
	case "rehearse-portfolio":
		if len(args) == 1 {
			return object(c.portfolioRehearsal(ctx, args[0]))
		}
	case "rehearse-selector":
		// The 08:15 signal rehearsal of a release activation: its acceptance
		// evidence.
		if len(args) == 3 {
			report, err := c.rehearseDecision(ctx, args[0], args[1], args[2], args[2])
			if err != nil {
				// The rehearsal's stage and the Runtime's rejection stage are
				// the only record of why a release activation stopped (#260):
				// a host control event for `timeline <date>/control`, and the
				// same tokens on the failure for the release alert.
				details := report.details()
				if !c.commandLost {
					c.recovery.emit("rehearsal."+recoveryString(details, "rehearsal_stage"), report.errorCode, 1, details)
				}
				return CommandResult{ExitCode: 1}, &Failure{Code: safeReason(err, "paper_rehearsal_failed"), Details: details}
			}
			return CommandResult{Stdout: recoveryCanonical(recoveryObject{"active_selector_rehearsal": report.active})}, nil
		}
	case "rehearse-batch":
		if len(args) == 1 {
			return object(c.portfolioValidationBatch(ctx, args[0]))
		}
	}
	return CommandResult{ExitCode: 1}, fail("capability_arguments_invalid")
}

func (c *Controller) paperRoot() string { return filepath.Join(c.cfg.Root, "paper") }

// paperExec runs one command inside the running Paper container. The child
// never inherits the owned trading locks; a runner failure and a non-zero exit
// are both reported as the result, never logged here.
func (c *Controller) paperExec(ctx context.Context, timeout time.Duration, input []byte, args ...string) (CommandResult, error) {
	command := []string{"exec"}
	if input != nil {
		command = append(command, "-i")
	}
	command = append(append(command, c.cfg.Paper), args...)
	return c.runContainerCommand(ctx, Command{Name: "docker", Args: command, Input: input, Timeout: timeout, ExtraFiles: []*os.File{}})
}

// runContainerCommand runs one docker command whose work happens inside a
// container. A runner failure (timeout, kill, unavailable daemon) means that
// work may still be running: the controller remembers it, so the capability's
// outcome is unknown and never a known failure.
func (c *Controller) runContainerCommand(ctx context.Context, command Command) (CommandResult, error) {
	result, err := c.cfg.Runner.Run(ctx, command)
	if err != nil {
		c.commandLost = true
		if result.ExitCode == 0 {
			result.ExitCode = 1
		}
		return result, err
	}
	return result, nil
}

// containerPath maps a host path under the Paper storage to the path the
// Paper container sees for it; anything else is refused.
func (c *Controller) containerPath(host string) (string, error) {
	paper := c.paperRoot()
	for _, mapping := range []struct{ host, container string }{
		{filepath.Join(paper, "runtime"), containerState},
		{filepath.Join(paper, "exports"), containerWorkspace + "/exports"},
		{filepath.Join(paper, "workspace"), containerWorkspace},
	} {
		relative, err := filepath.Rel(mapping.host, host)
		if err != nil || relative == "." || relative == ".." || strings.HasPrefix(relative, ".."+string(filepath.Separator)) {
			continue
		}
		return mapping.container + "/" + filepath.ToSlash(relative), nil
	}
	return "", fail("paper_host_path_invalid")
}

// toolEnvelope keeps only the final non-empty line of a Tool's stdout and
// requires it to be a JSON object; Shioaji/Solace may write connection events
// before the bounded envelope. An envelope that says error is a failure even
// when the Tool exited zero.
func toolEnvelope(result CommandResult) ([]byte, recoveryObject, error) {
	var line []byte
	for _, candidate := range bytes.Split(result.Stdout, []byte("\n")) {
		if trimmed := bytes.TrimSpace(candidate); len(trimmed) > 0 {
			line = trimmed
		}
	}
	if len(line) == 0 {
		return recoveryCanonical(recoveryObject{"status": "error", "error": recoveryObject{"code": "host_tool_response_missing"}}), nil, fail("host_tool_response_missing")
	}
	value, err := recoveryJSON(line)
	if err != nil {
		return recoveryCanonical(recoveryObject{"status": "error", "error": recoveryObject{"code": "host_tool_response_invalid"}}), nil, fail("host_tool_response_invalid")
	}
	if result.ExitCode != 0 || value["status"] == "error" {
		return line, value, fail("host_tool_failed")
	}
	return line, value, nil
}

// paperHostTool runs one quant-host-tool request through the Paper container
// and returns its final envelope. The exit code accompanies a failure for the
// diagnostic recorder; it is never a public classification by itself.
func (c *Controller) paperHostTool(ctx context.Context, args ...string) ([]byte, recoveryObject, int, error) {
	result, runErr := c.paperExec(ctx, 170*time.Second, nil, append([]string{runtimeEntrypoint, "quant-host-tool"}, args...)...)
	if runErr != nil {
		return recoveryCanonical(recoveryObject{"status": "error", "error": recoveryObject{"code": "host_tool_response_missing"}}), nil, 1, fail("host_tool_response_missing")
	}
	raw, value, err := toolEnvelope(result)
	exit := result.ExitCode
	if err != nil && exit == 0 {
		exit = 1
	}
	return raw, value, exit, err
}

func capabilityNonce(bytesWanted int) (string, error) {
	raw := make([]byte, bytesWanted)
	if _, err := rand.Read(raw); err != nil {
		return "", fail("capability_nonce_unavailable")
	}
	return hex.EncodeToString(raw), nil
}

// recorderPath is the diagnostics recorder the bundle installs; tests point
// the configuration at their own copy.
func (c *Controller) recorderPath() string {
	if path := c.cfg.Configuration["diagnostics_recorder"]; path != "" {
		return path
	}
	return diagnosticsRecorder
}

// recorderPresent says whether the passive diagnostics recorder is installed;
// without it every stage is simply not recorded, never a failure.
func (c *Controller) recorderPresent() bool {
	info, err := os.Lstat(c.recorderPath())
	return err == nil && info.Mode().IsRegular()
}

// record runs the diagnostics recorder once, best effort, with the bounded
// payload on stdin. Its result never changes the capability's own result.
func (c *Controller) record(ctx context.Context, timeout time.Duration, payload []byte, args ...string) {
	if !c.recorderPresent() {
		return
	}
	if len(payload) == 0 {
		payload = []byte("{}")
	}
	recordCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), timeout)
	defer cancel()
	_, _ = c.cfg.Runner.Run(recordCtx, Command{Name: "python3", Args: append([]string{"-B", c.recorderPath()}, args...), Input: payload, Timeout: timeout, Env: []string{"AIQL_PAPER_CONTAINER=" + c.cfg.Paper}, ExtraFiles: []*os.File{}})
}
