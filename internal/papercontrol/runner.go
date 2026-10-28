package papercontrol

import (
	"bytes"
	"context"
	"errors"
	"io"
	"os"
	"os/exec"
	"strings"
	"time"
)

const commandOutputLimit = 4 * 1024 * 1024
const commandWaitDelay = 5 * time.Second

type boundedOutput struct {
	buffer   bytes.Buffer
	overflow bool
}

func (b *boundedOutput) Write(p []byte) (int, error) {
	n := len(p)
	remaining := commandOutputLimit - b.buffer.Len()
	if remaining < len(p) {
		b.overflow = true
		p = p[:remaining]
	}
	_, _ = b.buffer.Write(p)
	return n, nil
}

type ExecRunner struct{ Files func() []*os.File }

// processEnvironment is the controller's own environment, which every child
// inherits; a command's Env is appended to it.
func processEnvironment() []string { return os.Environ() }

// commandTimeoutCap bounds every command except the one-day Trial session.
// The Development Tool, Host Tool and Trial QA runs are the longest under it.
const commandTimeoutCap = 30 * time.Minute

func (r ExecRunner) Run(parent context.Context, c Command) (CommandResult, error) {
	maximum := commandTimeoutCap
	// The retained one-day Trial owns its existing bounded session loop. It
	// is the sole long-running capability; arbitrary tools keep the short cap.
	if c.Name == "docker" && len(c.Args) >= 6 && c.Args[0] == "exec" && (c.Args[1] == "aiql-operational" || recoverySHA.MatchString(c.Args[1])) && strings.Join(c.Args[2:6], " ") == "/opt/aiql/bin/entrypoint quant-cloud-runtime paper-day session" {
		maximum = 8 * time.Hour
	}
	if parent == nil || strings.TrimSpace(c.Name) == "" || len(c.Args) > 256 || c.Timeout <= 0 || c.Timeout > maximum {
		return CommandResult{}, fail("control_command_invalid")
	}
	ctx, cancel := context.WithTimeout(parent, c.Timeout)
	defer cancel()
	command := exec.CommandContext(ctx, c.Name, c.Args...)
	command.Stdin = bytes.NewReader(c.Input)
	command.Env = append(processEnvironment(), c.Env...)
	command.ExtraFiles = c.ExtraFiles
	if c.ExtraFiles == nil && r.Files != nil {
		command.ExtraFiles = r.Files()
	}
	configureProcess(command)
	// An orphaned descendant that inherited the output pipes must not hold
	// Run open after the tool itself has exited.
	command.WaitDelay = commandWaitDelay
	var stdout, stderr boundedOutput
	command.Stdout, command.Stderr = &stdout, &stderr
	err := command.Run()
	if errors.Is(err, exec.ErrWaitDelay) && command.ProcessState != nil {
		err = nil
	}
	result := CommandResult{Stdout: stdout.buffer.Bytes(), Stderr: stderr.buffer.Bytes()}
	if command.ProcessState != nil {
		result.ExitCode = command.ProcessState.ExitCode()
	}
	if ctx.Err() != nil {
		return result, fail("control_command_timeout")
	}
	if stdout.overflow || stderr.overflow {
		return CommandResult{ExitCode: 1}, fail("control_command_output_limit")
	}
	var terminal *exec.ExitError
	if errors.As(err, &terminal) {
		return result, nil
	}
	if err != nil {
		return result, fail("control_command_unavailable")
	}
	return result, nil
}

// BackgroundRunner starts a process that must serve while another command
// runs: the model proxy container. The process receives its Input on stdin,
// writes nowhere, and is killed when its bound ends or Wait's context does.
type BackgroundRunner interface {
	Start(context.Context, Command) (BackgroundProcess, error)
}

// BackgroundProcess is one started background command.
type BackgroundProcess interface {
	// Wait returns once the process has exited; a finished ctx kills it first.
	Wait(context.Context) error
}

type execProcess struct {
	cancel context.CancelFunc
	done   chan error
}

func (p *execProcess) Wait(ctx context.Context) error {
	defer p.cancel()
	select {
	case err := <-p.done:
		return err
	case <-ctx.Done():
		p.cancel()
		return <-p.done
	}
}

// backgroundInputLimit keeps a handed-over Input inside one pipe buffer, so
// writing it never waits for the process to read.
const backgroundInputLimit = 16 * 1024

// Start launches a command that outlives Run. Its Input is written to stdin
// before Start returns and never retained, so the caller may clear its copy;
// stdout and stderr are discarded; the owned trading locks are never
// inherited; the command's own Timeout bounds its lifetime.
func (r ExecRunner) Start(parent context.Context, c Command) (BackgroundProcess, error) {
	if parent == nil || strings.TrimSpace(c.Name) == "" || len(c.Args) > 256 || c.Timeout <= 0 || c.Timeout > 25*time.Minute || len(c.Input) > backgroundInputLimit {
		return nil, fail("control_command_invalid")
	}
	ctx, cancel := context.WithTimeout(parent, c.Timeout)
	command := exec.CommandContext(ctx, c.Name, c.Args...)
	stdin, err := command.StdinPipe()
	if err != nil {
		cancel()
		return nil, fail("control_command_unavailable")
	}
	command.Stdout, command.Stderr = io.Discard, io.Discard
	command.Env = append(processEnvironment(), c.Env...)
	command.ExtraFiles = []*os.File{}
	configureProcess(command)
	command.WaitDelay = commandWaitDelay
	if err := command.Start(); err != nil {
		cancel()
		return nil, fail("control_command_unavailable")
	}
	_, writeErr := stdin.Write(c.Input)
	closeErr := stdin.Close()
	process := &execProcess{cancel: cancel, done: make(chan error, 1)}
	go func() { process.done <- command.Wait() }()
	if writeErr != nil || closeErr != nil {
		cancel()
		<-process.done
		return nil, fail("control_command_unavailable")
	}
	return process, nil
}

// DecodeLastObject accepts SDK connection chatter only before the final JSON
// line. It never reports the rejected provider text in an error.
func DecodeLastObject(raw []byte, target any) error {
	line := bytes.TrimSpace(raw)
	if i := bytes.LastIndexByte(line, '\n'); i >= 0 {
		line = bytes.TrimSpace(line[i+1:])
	}
	if len(line) == 0 || len(line) > commandOutputLimit || line[0] != '{' {
		return fail("control_response_invalid")
	}
	return decodeObject(line, target)
}

func readBounded(path string, maximum int64) ([]byte, error) {
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() > maximum {
		return nil, fail("control_file_invalid")
	}
	f, err := os.Open(path)
	if err != nil {
		return nil, fail("control_file_unavailable")
	}
	defer f.Close()
	opened, err := f.Stat()
	if err != nil || !os.SameFile(info, opened) {
		return nil, fail("control_file_changed")
	}
	raw, err := io.ReadAll(io.LimitReader(f, maximum+1))
	if err != nil || int64(len(raw)) > maximum {
		return nil, fail("control_file_invalid")
	}
	return raw, nil
}
