package papercontrol

import (
	"context"
	"strings"
	"testing"
	"time"
)

func rejectedRiskTerminal() CommandResult {
	return recoveryTestObject(recoveryObject{"status": "rejected", "risk_allowed": false, "risk_reason_code": "daily_new_risk_blocked", "risk_state": "new_risk_blocked", "broker_order_created": false, "transaction_authority": false, "pending_order": false, "day_lane_flat": true, "multi_day_held": false, "simulation": true, "live_effect": "none"})
}

func TestTickRiskRejectionIsKnownAndKeepsExactReason(t *testing.T) {
	for _, session := range []string{"day", "night"} {
		t.Run(session, func(t *testing.T) {
			var c *Controller
			opens := 0
			if session == "day" {
				f := newDecisionFixture(t)
				f.now = time.Date(2026, 10, 13, 8, 47, 0, 0, f.now.Location())
				c = f.c
				c.cfg.Runner = recoveryTestRunner(func(ctx context.Context, command Command) (CommandResult, error) {
					if command.Name == "docker" && command.Args[0] == "inspect" {
						return CommandResult{Stdout: []byte(strings.Repeat("c", 64))}, nil
					}
					if decisionCommand(command.Args, "paper-day") == "ensure-decision" {
						return recoveryTestObject(recoveryObject{"status": "ready"}), nil
					}
					if decisionCommand(command.Args, "paper-portfolio") == "open-daily" {
						opens++
						return rejectedRiskTerminal(), nil
					}
					return f.run(ctx, command)
				})
				c.recovery.cfg.Runner = c.cfg.Runner
			} else {
				p := newNightFixture(t, "long")
				c = p.c
				original := p.f.override
				p.f.override = func(command Command) (CommandResult, bool) {
					if decisionCommand(command.Args, "paper-portfolio") == "open" {
						opens++
						return rejectedRiskTerminal(), true
					}
					return original(command)
				}
			}
			out, err := c.Tick(context.Background())
			last := len(out.Steps) - 1
			if err != nil || opens != 1 || last < 0 || out.Steps[last].Status != "rejected" || out.Steps[last].Reason != "daily_new_risk_blocked" {
				t.Fatal("known denial became unknown or lost reason", out, err)
			}
			// Every earlier step is a multi-day entry that stayed cash.
			for _, step := range out.Steps[:last] {
				if step.Status != "multi_day_signal_cash" {
					t.Fatal("an earlier entry step did not stay cash", out)
				}
			}
			if recoveryExists(c.runtimeCommandPath()) || recoveryExists(c.recovery.gate) {
				t.Fatal("verified zero-order denial left unknown-operation Gate")
			}
		})
	}
}
