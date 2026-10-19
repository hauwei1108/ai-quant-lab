//go:build linux

package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/papercontrol"
)

// This binary belongs to Host QA only. It must never be copied into the
// Runtime image; its peer Runtime test binary has no papercontrol import.
type hostJoinedConfig struct {
	Root, Source, Python, State, Program, Selection, Image     string
	HostRoot, StateDir, RuntimeBinary, Clock, Prefix, Receipts string
	RuntimeProbe                                               json.RawMessage
	Units                                                      map[string]string
}

func TestHostLifecycleChild(t *testing.T) {
	path := os.Getenv("AIQL_PRIVATE_HOST_CONFIG")
	if path == "" {
		return
	}
	if os.Getenv("AIQL_PRIVATE_SYSTEMD_TEST") != "1" {
		t.Fatal("explicit private Host test required")
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var p hostJoinedConfig
	if json.Unmarshal(raw, &p) != nil {
		t.Fatal("invalid private Host configuration")
	}
	rel, err := filepath.Rel(os.TempDir(), p.Root)
	if err != nil || rel == "." || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) || !strings.HasPrefix(p.Prefix, "aiql-private-qa-") || p.Image != "000000000000.dkr.ecr.ap-east-2.amazonaws.com/qa@sha256:"+strings.Repeat("d", 64) {
		t.Fatal("Host test must be private and synthetic")
	}
	var args []string
	for i, value := range os.Args {
		if value == "--" {
			args = os.Args[i+1:]
			break
		}
	}
	if len(args) == 0 {
		t.Fatal("missing private action")
	}
	if args[0] == "render-units" {
		daily, e1 := os.ReadFile(filepath.Join(p.Source, "workspace/automation/definitions/paper-day-plan-3.0.0.yaml"))
		trial, e2 := os.ReadFile(filepath.Join(p.Source, "workspace/automation/definitions/qualified-single-day-paper-trial-day-plan-1.0.0.yaml"))
		if e1 != nil || e2 != nil {
			t.Fatal("missing canonical Plan")
		}
		units, e := papercontrol.RenderUnits(daily, trial)
		if e != nil {
			t.Fatal(e)
		}
		_ = json.NewEncoder(os.Stdout).Encode(units)
		os.Exit(0)
	}
	locker := papercontrol.NewFileLocker()
	defer locker.Close()
	runner := &hostJoinedRunner{t: t, p: p, configPath: path, files: locker.Files}
	cfg := papercontrol.Config{Root: p.HostRoot, StateDir: p.StateDir, Runner: runner, Locks: locker, Now: runner.now, ShareFile: func(string) error { return nil }, Configuration: map[string]string{"INVOCATION_ID": os.Getenv("INVOCATION_ID"), "REGION": "private", "ALERT_TOPIC": "private", "LOG_GROUP": "private"}}
	code := runConfigured(context.Background(), args, cfg, os.Stdout)
	_ = locker.Close()
	os.Exit(code)
}

type hostJoinedRunner struct {
	t          *testing.T
	p          hostJoinedConfig
	configPath string
	files      func() []*os.File
}

func (r *hostJoinedRunner) now() time.Time {
	raw, err := os.ReadFile(r.p.Clock)
	if err != nil {
		r.t.Fatal(err)
	}
	at, err := time.Parse(time.RFC3339Nano, strings.TrimSpace(string(raw)))
	if err != nil {
		r.t.Fatal(err)
	}
	return at
}
func (r *hostJoinedRunner) actualUnit(name string) string {
	if v := r.p.Units[name]; v != "" {
		return v
	}
	if strings.HasSuffix(name, ".service") || strings.HasSuffix(name, ".timer") {
		return r.p.Prefix + "-absent-" + strings.TrimPrefix(name, "aiql-")
	}
	return name
}
func (r *hostJoinedRunner) execute(ctx context.Context, command papercontrol.Command) (papercontrol.CommandResult, error) {
	bounded, cancel := context.WithTimeout(ctx, command.Timeout)
	defer cancel()
	c := exec.CommandContext(bounded, command.Name, command.Args...)
	c.Stdin = bytes.NewReader(command.Input)
	c.Env = []string{"PATH=" + os.Getenv("PATH"), "TMPDIR=" + os.Getenv("TMPDIR"), "PYTHONDONTWRITEBYTECODE=1", "PYTHONUTF8=1"}
	c.ExtraFiles = command.ExtraFiles
	if len(c.ExtraFiles) == 0 {
		c.ExtraFiles = r.files()
	}
	var out, diagnostic bytes.Buffer
	c.Stdout = &out
	c.Stderr = &diagnostic
	err := c.Run()
	code := 0
	if err != nil {
		if e, ok := err.(*exec.ExitError); ok {
			code = e.ExitCode()
			err = nil
		}
	}
	return papercontrol.CommandResult{ExitCode: code, Stdout: out.Bytes(), Stderr: diagnostic.Bytes()}, err
}
func (r *hostJoinedRunner) runtime(ctx context.Context, args []string, input []byte, command papercontrol.Command) (papercontrol.CommandResult, error) {
	var probe map[string]any
	if json.Unmarshal(r.p.RuntimeProbe, &probe) != nil {
		r.t.Fatal("invalid Runtime fixture")
	}
	translated := append([]string{}, args...)
	for i, v := range translated {
		switch v {
		case "/opt/aiql":
			translated[i] = r.p.Root
		case "/var/lib/aiql/runtime.sqlite3":
			translated[i] = filepath.Join(r.p.Root, "runtime.sqlite3")
		case "/var/lib/aiql/agent-paper-runtime-context.json":
			translated[i] = r.p.Selection
		default:
			if strings.HasPrefix(v, "/opt/aiql/") {
				translated[i] = filepath.Join(r.p.Root, strings.TrimPrefix(v, "/opt/aiql/"))
			}
		}
		if i > 0 && translated[i-1] == "--task-context" && strings.HasSuffix(v, "-portfolio-program.json") {
			translated[i] = r.p.Program
		}
	}
	if translated[0] != "paper-control" {
		translated = append(translated, "--operation-log-db", filepath.Join(r.p.Root, "operation-log.sqlite3"))
	}
	probe["Action"], probe["At"], probe["RuntimeArguments"], probe["RuntimeInput"] = "host-joined-runtime", r.now(), translated, input
	raw, _ := json.Marshal(probe)
	file, err := os.CreateTemp(r.p.Root, "host-runtime-*.json")
	if err != nil {
		return papercontrol.CommandResult{}, err
	}
	name := file.Name()
	defer os.Remove(name)
	_, err = file.Write(raw)
	_ = file.Close()
	if err != nil {
		return papercontrol.CommandResult{}, err
	}
	command.Name = "/usr/bin/env"
	command.Args = []string{"AIQL_PRIVATE_SYSTEMD_TEST=1", "AIQL_LIFECYCLE_CLI_CONFIG=" + name, "AIQL_IMAGE_DIGEST=" + r.p.Image, r.p.RuntimeBinary, "-test.run=^TestPortfolioLifecycleCLIChild$"}
	command.Input = nil
	result, runErr := r.execute(ctx, command)
	if runErr != nil || result.ExitCode != 0 {
		fmt.Fprintf(os.Stderr, "private Runtime fixture %s/%s: %v stdout=%s stderr=%s\n", args[0], args[1], runErr, result.Stdout, result.Stderr)
	}
	return result, runErr
}
func (r *hostJoinedRunner) Run(ctx context.Context, command papercontrol.Command) (papercontrol.CommandResult, error) {
	switch command.Name {
	case "systemctl":
		if len(command.Args) == 2 && command.Args[0] == "is-active" && command.Args[1] == "aiql-host-broker.service" {
			return papercontrol.CommandResult{Stdout: []byte("active")}, nil
		}
		original := append([]string{}, command.Args...)
		command.Args = append([]string{}, original...)
		for i, v := range original {
			command.Args[i] = r.actualUnit(v)
		}
		result, err := r.execute(ctx, command)
		for _, v := range original {
			result.Stdout = bytes.ReplaceAll(result.Stdout, []byte("Id="+r.actualUnit(v)+"\n"), []byte("Id="+v+"\n"))
		}
		return result, err
	case "systemd-run":
		index := -1
		for i, v := range command.Args {
			if v == "/usr/local/bin/aiql-agent-paper-log-uploader" {
				return papercontrol.CommandResult{}, nil
			}
			if v == "/usr/local/bin/aiql-agent-paper" {
				index = i
			}
		}
		if index < 0 || index+1 >= len(command.Args) || (command.Args[index+1] != "notify" && command.Args[index+1] != "collect-service") {
			return papercontrol.CommandResult{}, fmt.Errorf("unexpected private dispatch")
		}
		args := append([]string{}, command.Args[:index]...)
		for i, v := range args {
			if i > 0 && args[i-1] == "--unit" {
				args[i] = r.p.Prefix + "-" + v
			}
			if strings.HasPrefix(v, "After=") {
				args[i] = "After=" + r.actualUnit(strings.TrimPrefix(v, "After="))
			}
		}
		args = append(args, "/usr/bin/env", "TMPDIR="+os.Getenv("TMPDIR"), "AIQL_PRIVATE_SYSTEMD_TEST=1", "AIQL_PRIVATE_HOST_CONFIG="+r.configPath, os.Args[0], "-test.run=^TestHostLifecycleChild$", "--")
		command.Args = append(args, command.Args[index+1:]...)
		return r.execute(ctx, command)
	case "aws":
		if len(command.Args) != 8 || command.Args[0] != "sns" || command.Args[1] != "publish" || command.Args[6] != "--message" {
			return papercontrol.CommandResult{}, fmt.Errorf("unexpected external capability")
		}
		file, err := os.OpenFile(r.p.Receipts, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0600)
		if err != nil {
			return papercontrol.CommandResult{}, err
		}
		_, err = file.WriteString(command.Args[7] + "\n")
		_ = file.Close()
		return papercontrol.CommandResult{}, err
	case "/usr/local/bin/aiql-agent-paper-log-uploader":
		if len(command.Args) != 4 || command.Args[0] != "capture" || (command.Args[2] != "portfolio-tick" && command.Args[2] != "portfolio-safety") {
			return papercontrol.CommandResult{}, fmt.Errorf("unexpected private capture")
		}
		raw, _ := json.Marshal(command.Args)
		file, err := os.OpenFile(filepath.Join(r.p.Root, "service-receipts"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0600)
		if err != nil {
			return papercontrol.CommandResult{}, err
		}
		_, err = file.Write(append(raw, '\n'))
		_ = file.Close()
		return papercontrol.CommandResult{}, err
	case "readlink":
		return papercontrol.CommandResult{Stdout: []byte("/private/" + strings.Repeat("d", 64))}, nil
	case "/usr/local/bin/aiql-paper-tools":
		if len(command.Args) == 1 && command.Args[0] == "ensure-host-broker" {
			return papercontrol.CommandResult{}, nil
		}
	case "docker":
		if command.Args[0] == "inspect" {
			target := command.Args[len(command.Args)-1]
			if target == "aiql-live" {
				return papercontrol.CommandResult{Stdout: []byte("exited")}, nil
			}
			if strings.Contains(strings.Join(command.Args, " "), "{{.Id}}") {
				return papercontrol.CommandResult{Stdout: []byte(strings.Repeat("c", 64))}, nil
			}
			return papercontrol.CommandResult{Stdout: []byte("running|healthy|" + r.p.Image)}, nil
		}
		if len(command.Args) > 2 && command.Args[0] == "exec" {
			for i, v := range command.Args {
				if v == "quant-cloud-runtime" {
					return r.runtime(ctx, command.Args[i+1:], command.Input, command)
				}
				if v == "quant-host-tool" {
					if strings.Join(command.Args[i+1:i+3], " ") != "broker simulation-snapshot" {
						return papercontrol.CommandResult{}, fmt.Errorf("only snapshot adapter allowed")
					}
					args := append([]string{"-B", "-m", "tools.broker.tests.portfolio_lifecycle_fixture", r.p.State, r.now().Format(time.RFC3339Nano)}, command.Args[i+2:]...)
					for j, arg := range args {
						if strings.HasPrefix(arg, "/opt/aiql/") {
							args[j] = filepath.Join(r.p.HostRoot, "paper", strings.TrimPrefix(arg, "/opt/aiql/"))
						}
					}
					command.Name = r.p.Python
					command.Args = args
					prior, err := os.Getwd()
					if err != nil {
						return papercontrol.CommandResult{}, err
					}
					if err = os.Chdir(r.p.Source); err != nil {
						return papercontrol.CommandResult{}, err
					}
					defer os.Chdir(prior)
					return r.execute(ctx, command)
				}
			}
			if strings.Contains(strings.Join(command.Args, " "), "test -S /run/aiql-broker/broker.sock") {
				return papercontrol.CommandResult{}, nil
			}
		}
	}
	return papercontrol.CommandResult{}, fmt.Errorf("unexpected private Host command: %s", command.Name)
}
