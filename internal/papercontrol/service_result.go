package papercontrol

import (
	"context"
	"strconv"
	"strings"
	"time"
)

func serviceIdentity(action string) (unit, component string) {
	switch action {
	case "portfolio-tick":
		return "aiql-portfolio-paper-tick.service", "portfolio-tick"
	case "portfolio-safety":
		return "aiql-portfolio-paper-failure-safety.service", "portfolio-safety"
	case "decide-premarket", "decide-intraday":
		phase := strings.TrimPrefix(action, "decide-")
		return "aiql-agent-paper-decision-" + phase + ".service", phase
	case "trial-decide-premarket", "trial-decide-intraday":
		phase := strings.TrimPrefix(action, "trial-decide-")
		return "aiql-qualified-paper-trial-decision-" + phase + ".service", phase
	case "trial-run-session":
		return "aiql-qualified-paper-trial-session.service", "session"
	case "trial-eod-safety":
		return "aiql-qualified-paper-trial-eod.service", "eod"
	case "trial-failure-safety":
		return "aiql-qualified-paper-trial-failure-safety.service", "eod"
	}
	return "", ""
}

// FinishService is the sole ExecStopPost hook. Even a failed model cleanup
// schedules the collector, which observes the actual final systemd result.
func (c *Controller) FinishService(ctx context.Context, action, invocation string) (Outcome, error) {
	unit, _ := serviceIdentity(action)
	if unit == "" || !controlInvocation(invocation) || c.cfg.Configuration["INVOCATION_ID"] != invocation {
		return Outcome{}, fail("service_identity_invalid")
	}
	defer c.dispatchServiceCollector(action, invocation)
	out := c.outcome("finish-service", "collector_dispatched", "", Binding{})
	if strings.Contains(action, "decide-") {
		_, err := c.CleanupWorker(ctx, invocation)
		return out, err
	}
	return out, nil
}

func (c *Controller) dispatchServiceCollector(action, invocation string) {
	unit, _ := serviceIdentity(action)
	if unit == "" {
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 200*time.Millisecond)
	defer cancel()
	// After creates an ordering/reference edge without starting the source.
	// It keeps an Owner-paused oneshot from being garbage-collected before its
	// exact InvocationID and terminal result have been read by this collector.
	_, _ = c.cfg.Runner.Run(ctx, Command{Name: "systemd-run", Args: []string{"--no-block", "--quiet", "--collect", "--unit", "aiql-paper-result-" + invocation, "--property", "Type=oneshot", "--property", "After=" + unit, "--property", "TimeoutStartSec=30s", "--property", "Restart=on-failure", "--property", "RestartSec=1s", "--property", "StartLimitIntervalSec=30s", "--property", "StartLimitBurst=3", "/usr/local/bin/aiql-agent-paper", "collect-service", action, invocation}, Timeout: 200 * time.Millisecond})
}

func (c *Controller) CollectService(ctx context.Context, action, invocation string) (any, error) {
	unit, component := serviceIdentity(action)
	if unit == "" || !controlInvocation(invocation) {
		return nil, fail("service_identity_invalid")
	}
	waitCtx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	for {
		units, err := c.recovery.units(waitCtx, []string{unit})
		if err != nil {
			return nil, err
		}
		state := units[unit]
		if state["InvocationID"] != invocation {
			return nil, fail("service_invocation_changed")
		}
		if state["LoadState"] != "loaded" {
			return nil, fail("service_terminal_unknown")
		}
		if recoveryHas([]string{"inactive", "failed"}, state["ActiveState"]) && (state["Job"] == "" || state["Job"] == "0") {
			exit, err := strconv.Atoi(state["ExecMainStatus"])
			if err != nil || exit < 0 || exit > 255 || state["Result"] == "" {
				return nil, fail("service_terminal_unknown")
			}
			status := exit
			if (state["Result"] != "success" || state["ActiveState"] != "inactive") && status == 0 {
				status = 1
			}
			if status != 0 {
				alert := component
				if alert == "portfolio-tick" {
					alert = "session"
				}
				if alert == "portfolio-safety" {
					alert = "eod"
				}
				defer c.dispatchNotification(alert, "failed")
			}
			result, err := c.cfg.Runner.Run(ctx, Command{Name: "/usr/local/bin/aiql-agent-paper-log-uploader", Args: []string{"capture", "agent-paper-log-" + invocation, component, strconv.Itoa(status)}, Env: c.adapterEnvironment(), Timeout: 5 * time.Second})
			if err != nil || result.ExitCode != 0 {
				return nil, fail("service_capture_pending")
			}
			return map[string]any{"status": "observed", "unit": unit, "invocation_id": invocation, "service_result": state["Result"], "exit_code": exit, "service_success": status == 0, "transaction_authority": false, "live_effect": "none"}, nil
		}
		timer := time.NewTimer(100 * time.Millisecond)
		select {
		case <-waitCtx.Done():
			timer.Stop()
			return nil, fail("service_terminal_pending")
		case <-timer.C:
		}
	}
}
