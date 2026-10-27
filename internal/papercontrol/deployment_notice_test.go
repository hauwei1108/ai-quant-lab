package papercontrol

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestDeploymentFailureNoticeIsIndependentFiniteAndPreservesOutcome(t *testing.T) {
	for _, action := range []string{"release", "migrate-daily", "switch-paper", "upgrade-paper", "recover-release"} {
		for _, journal := range []string{"ok", "nonzero", "timeout"} {
			t.Run(action+"/"+journal, func(t *testing.T) {
				calls := 0
				state := t.TempDir()
				cfg := Config{StateDir: state, Runner: recoveryTestRunner(func(ctx context.Context, cmd Command) (CommandResult, error) {
					calls++
					if cmd.Name != "systemd-cat" || cmd.ExtraFiles == nil || len(cmd.ExtraFiles) != 0 || cmd.Timeout > 2*time.Second {
						t.Fatal("notice can inherit transaction locks or block")
					}
					if _, ok := ctx.Deadline(); !ok {
						t.Fatal("notice journal line has no deadline")
					}
					if strings.Join(cmd.Args, " ") != "-t aiql-alert -p err" {
						t.Fatal("journal line is not an err-priority alert", cmd.Args)
					}
					var value map[string]any
					if json.Unmarshal(cmd.Input, &value) != nil || value["action"] != action || value["error_code"] != "paper_release_failed" || value["transaction_authority"] != false {
						t.Fatal("notice lost fixed result", string(cmd.Input))
					}
					if recoveryMap(value["outcome"])["original_restored"] != true || strings.Contains(string(cmd.Input), "PRIVATE_") {
						t.Fatal("notice lost recovery or leaked source", string(cmd.Input))
					}
					if journal == "timeout" {
						return CommandResult{}, context.DeadlineExceeded
					}
					if journal == "nonzero" {
						return CommandResult{ExitCode: 31}, nil
					}
					return CommandResult{}, nil
				})}
				value := DeploymentResult{"original_restored": true, "private": "PRIVATE_SOURCE"}
				err := &Failure{Code: "paper_release_failed", Details: map[string]any{"message": "PRIVATE_PROVIDER"}}
				NotifyDeploymentResult(cfg, action, value, err)
				if calls != 1 || value["original_restored"] != true || err.Code != "paper_release_failed" {
					t.Fatal("notification changed transaction")
				}
				// The file is the record even when the journal is unavailable.
				files, _ := filepath.Glob(filepath.Join(state, "alerts", "*.json"))
				if len(files) != 1 {
					t.Fatalf("alert files %v", files)
				}
				raw, readErr := os.ReadFile(files[0])
				name := filepath.Base(files[0])
				if readErr != nil || strings.Contains(string(raw), "PRIVATE_") || !strings.Contains(string(raw), `"component":"release"`) || !strings.Contains(name, "-release-failed-") {
					t.Fatalf("%s: %s %v", name, raw, readErr)
				}
				var recorded map[string]any
				if json.Unmarshal(raw, &recorded) != nil || recorded["action"] != action || recorded["status"] != "failed" {
					t.Fatal(string(raw))
				}
			})
		}
	}
}

func TestDeploymentNoticeDoesNotInventFailuresOrNotifyReadOnlyStatus(t *testing.T) {
	calls := 0
	state := t.TempDir()
	cfg := Config{StateDir: state, Runner: recoveryTestRunner(func(context.Context, Command) (CommandResult, error) { calls++; return CommandResult{}, nil })}
	NotifyDeploymentResult(cfg, "release", DeploymentResult{"status": "deployed"}, nil)
	NotifyDeploymentResult(cfg, "status", nil, errors.New("PRIVATE_ERROR"))
	NotifyDeploymentResult(cfg, "portfolio-recover", nil, errors.New("readonly verify rejected"))
	if files, _ := filepath.Glob(filepath.Join(state, "alerts", "*.json")); calls != 0 || len(files) != 0 {
		t.Fatal("unrequested success or observation notice")
	}
	NotifyDeploymentResult(cfg, "upgrade-paper", DeploymentResult{"committed": true, "cleanup_required": true}, nil)
	files, _ := filepath.Glob(filepath.Join(state, "alerts", "*.json"))
	if calls != 1 || len(files) != 1 || !strings.Contains(filepath.Base(files[0]), "-release-committed_cleanup_pending-") {
		t.Fatal("committed cleanup failure was hidden", files)
	}
}
