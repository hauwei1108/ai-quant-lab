// quant-paper-control is a privileged Host executable. It is never installed
// in the trading or decision container.
package main

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"flag"
	"io"
	"os"
	"os/signal"
	"os/user"
	"runtime"
	"strconv"
	"syscall"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/papercontrol"
)

// sourceRevision is set at link time by deploy/aws/prepare-host-control.py to
// the SHA-256 content address of the Go build inputs, never the git commit.
var sourceRevision = "unbuilt"

func main() {
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()
	os.Exit(run(ctx, os.Args[1:], os.Stdout))
}

func run(ctx context.Context, args []string, out io.Writer) int {
	emit := func(value any, err error) int { return emitResult(out, value, err) }
	if len(args) == 1 && args[0] == "self-check" {
		if !validRevision(sourceRevision) {
			return emit(nil, &papercontrol.Failure{Code: "source_revision_invalid"})
		}
		return emit(map[string]any{"status": "ok", "os": runtime.GOOS, "arch": runtime.GOARCH, "source_revision": sourceRevision, "transaction_authority": false, "live_effect": "none"}, nil)
	}
	if runtime.GOOS != "linux" {
		return emit(nil, &papercontrol.Failure{Code: "host_linux_required"})
	}
	locker := papercontrol.NewFileLocker()
	defer locker.Close()
	cfg := papercontrol.Config{Root: "/srv/aiql", StateDir: "/var/lib/aiql-host", Paper: "aiql-operational", Runner: papercontrol.ExecRunner{Files: locker.Files}, Locks: locker, Configuration: map[string]string{}, ShareFile: shareRuntimeFile}
	if len(args) > 0 && (args[0] == "install-host-control" || args[0] == "upgrade-paper") {
		flags := flag.NewFlagSet(args[0], flag.ContinueOnError)
		flags.SetOutput(io.Discard)
		bundle := flags.String("bundle-root", "", "")
		source := flags.String("config-source", "", "")
		requestFile := flags.String("request-file", "", "")
		recoverOperation := flags.Bool("recover", false, "")
		if flags.Parse(args[1:]) != nil || flags.NArg() != 0 || *bundle == "" || *source == "" {
			return emit(nil, &papercontrol.Failure{Code: "install_arguments_invalid"})
		}
		if args[0] == "upgrade-paper" {
			configuration, err := papercontrol.ReadHostConfiguration(*source)
			if err != nil {
				return emit(nil, err)
			}
			cfg.Configuration = configuration
			configureEvents(&cfg, out)
			info, err := os.Lstat(*requestFile)
			if err != nil || !info.Mode().IsRegular() || info.Size() > 8192 {
				return emit(nil, &papercontrol.Failure{Code: "paper_upgrade_request_invalid"})
			}
			file, err := os.Open(*requestFile)
			if err != nil {
				return emit(nil, &papercontrol.Failure{Code: "paper_upgrade_request_invalid"})
			}
			raw, readErr := io.ReadAll(io.LimitReader(file, 8193))
			opened, statErr := file.Stat()
			_ = file.Close()
			if readErr != nil || statErr != nil || !os.SameFile(info, opened) || len(raw) > 8192 {
				return emit(nil, &papercontrol.Failure{Code: "paper_upgrade_request_invalid"})
			}
			deployment, err := papercontrol.NewDeployment(cfg)
			if err != nil {
				return emit(nil, err)
			}
			var value papercontrol.DeploymentResult
			if *recoverOperation {
				value, err = deployment.RecoverUpgrade(ctx, *bundle, *source, raw)
			} else {
				value, err = deployment.Upgrade(ctx, *bundle, *source, raw)
			}
			papercontrol.NotifyDeploymentResult(cfg, "upgrade-paper", value, err)
			return emit(value, err)
		}
		if *requestFile != "" || *recoverOperation {
			return emit(nil, &papercontrol.Failure{Code: "install_arguments_invalid"})
		}
		installer, err := papercontrol.NewInstaller(cfg)
		if err != nil {
			return emit(nil, err)
		}
		value, err := installer.InstallBundle(ctx, *bundle, *source)
		return emit(value, err)
	}
	if len(args) > 0 && args[0] == "bootstrap-host" {
		// Runs from the unpacked bundle before install-control, so the Owner's
		// configuration file is named explicitly and only validated here.
		flags := flag.NewFlagSet(args[0], flag.ContinueOnError)
		flags.SetOutput(io.Discard)
		source := flags.String("config", "", "")
		if flags.Parse(args[1:]) != nil || flags.NArg() != 0 || *source == "" {
			return emit(nil, &papercontrol.Failure{Code: "install_arguments_invalid"})
		}
		configuration, err := papercontrol.ReadHostConfiguration(*source)
		if err != nil {
			return emit(nil, err)
		}
		cfg.Configuration = configuration
		configureEvents(&cfg, out)
		value, err := papercontrol.BootstrapHost(ctx, cfg)
		return emit(value, err)
	}
	configuration, err := papercontrol.ReadHostConfiguration("/etc/aiql/host-control.conf")
	if err != nil {
		return emit(nil, err)
	}
	cfg.Configuration = configuration
	cfg.Configuration["INVOCATION_ID"] = os.Getenv("INVOCATION_ID")
	// Isolated rehearsal model calls have no systemd worker identity. Give
	// each call its own cleanup scope; normal tick/decision workers require
	// the real systemd invocation and never take this path.
	if len(args) > 0 && args[0] == "run-model" && cfg.Configuration["INVOCATION_ID"] == "" {
		var nonce [16]byte
		if _, err = rand.Read(nonce[:]); err != nil {
			return emit(nil, &papercontrol.Failure{Code: "model_invocation_unavailable"})
		}
		cfg.Configuration["INVOCATION_ID"] = hex.EncodeToString(nonce[:])
	}
	return runConfigured(ctx, args, cfg, out)
}

func emitResult(out io.Writer, value any, err error) int {
	if err != nil {
		failure := papercontrol.PublicError(err, value)
		_ = json.NewEncoder(out).Encode(map[string]any{"status": "error", "error_code": failure.Code, "details": failure.Details, "transaction_authority": false, "live_effect": "none"})
		return 1
	}
	if json.NewEncoder(out).Encode(value) != nil {
		return 1
	}
	return 0
}

// runConfigured is shared by the fixed production configuration and isolated
// CLI integration tests. It adds no production flags or alternate host roots.
func runConfigured(ctx context.Context, args []string, cfg papercontrol.Config, out io.Writer) int {
	configureEvents(&cfg, out)
	controller, err := papercontrol.NewController(cfg)
	if err != nil {
		return emitResult(out, nil, err)
	}
	value, err := controller.Execute(ctx, args)
	code := emitResult(out, value, err)
	if code != 0 && err == nil {
		// The result could not be written to the caller's output. Under systemd
		// both streams are the unit's journal, so the failure is kept on stderr.
		err = &papercontrol.Failure{Code: "control_output_unavailable"}
		now := time.Now()
		if cfg.Now != nil {
			now = cfg.Now()
		}
		_ = json.NewEncoder(terminalDiagnostics).Encode(papercontrol.Event{Stage: "host.control", Status: "failed", ErrorCode: "control_output_unavailable", At: now})
	}
	controller.NotifyCommandResult(args, value, err)
	if len(args) > 0 {
		papercontrol.NotifyDeploymentResult(cfg, args[0], value, err)
	}
	return code
}

// configureEvents streams every control event to the caller's output; under
// systemd that output is the unit's journal, the host's diagnostic record.
func configureEvents(cfg *papercontrol.Config, out io.Writer) {
	cfg.Emit = func(event papercontrol.Event) { _ = json.NewEncoder(out).Encode(event) }
}

// terminalDiagnostics receives the one event main emits itself: a control
// failure whose result could not be written to the caller's output.
var terminalDiagnostics io.Writer = os.Stderr

func validRevision(value string) bool {
	if len(value) != 64 {
		return false
	}
	for _, r := range value {
		if !(r >= '0' && r <= '9' || r >= 'a' && r <= 'f') {
			return false
		}
	}
	return true
}

func shareRuntimeFile(path string) error {
	info, err := os.Lstat(path)
	if err != nil || info.Mode()&os.ModeSymlink != 0 {
		return &papercontrol.Failure{Code: "runtime_share_invalid"}
	}
	group, err := user.LookupGroup("aiql-runtime")
	if err != nil {
		return &papercontrol.Failure{Code: "runtime_group_unavailable"}
	}
	gid, err := strconv.Atoi(group.Gid)
	if err != nil {
		return err
	}
	if err = os.Chown(path, 10001, gid); err != nil {
		return err
	}
	mode := os.FileMode(0640)
	if info.IsDir() {
		mode = 0770
	}
	return os.Chmod(path, mode)
}
