package papercontrol

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"testing"
	"time"
)

func TestDeploymentFailureNoticeIsIndependentFiniteAndPreservesOutcome(t *testing.T) {
	for _, action := range []string{"release", "migrate-daily", "switch-paper", "upgrade-paper", "recover-release"} {
		for _, dispatch := range []string{"ok", "nonzero", "timeout"} {
			t.Run(action+"/"+dispatch, func(t *testing.T) {
				calls := 0
				cfg := Config{Configuration: map[string]string{"REGION": "fixture-region", "ALERT_TOPIC": "fixture-topic"}, Runner: recoveryTestRunner(func(ctx context.Context, cmd Command) (CommandResult, error) {
					calls++
					if cmd.Name != "systemd-run" || cmd.ExtraFiles == nil || len(cmd.ExtraFiles) != 0 || cmd.Timeout > 200*time.Millisecond {
						t.Fatal("notice can inherit transaction locks or block")
					}
					if _, ok := ctx.Deadline(); !ok {
						t.Fatal("notice dispatch has no deadline")
					}
					message := decisionArg(cmd.Args, "--message")
					var value map[string]any
					if json.Unmarshal([]byte(message), &value) != nil || value["action"] != action || value["error_code"] != "paper_release_failed" || value["transaction_authority"] != false {
						t.Fatal("notice lost fixed result", message)
					}
					if recoveryMap(value["outcome"])["original_restored"] != true || strings.Contains(message, "PRIVATE_") {
						t.Fatal("notice lost recovery or leaked source", message)
					}
					if dispatch == "timeout" {
						return CommandResult{}, context.DeadlineExceeded
					}
					if dispatch == "nonzero" {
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
			})
		}
	}
}

func TestDeploymentNoticeDoesNotInventFailuresOrNotifyReadOnlyStatus(t *testing.T) {
	calls := 0
	cfg := Config{Configuration: map[string]string{"REGION": "fixture", "ALERT_TOPIC": "fixture"}, Runner: recoveryTestRunner(func(context.Context, Command) (CommandResult, error) { calls++; return CommandResult{}, nil })}
	NotifyDeploymentResult(cfg, "release", DeploymentResult{"status": "deployed"}, nil)
	NotifyDeploymentResult(cfg, "status", nil, errors.New("PRIVATE_ERROR"))
	NotifyDeploymentResult(cfg, "portfolio-recover", nil, errors.New("readonly verify rejected"))
	if calls != 0 {
		t.Fatal("unrequested success or observation notice")
	}
	NotifyDeploymentResult(cfg, "upgrade-paper", DeploymentResult{"committed": true, "cleanup_required": true}, nil)
	if calls != 1 {
		t.Fatal("committed cleanup failure was hidden")
	}
}
