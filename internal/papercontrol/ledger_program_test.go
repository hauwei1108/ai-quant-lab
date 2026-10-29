package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func ledgerProgramObserved(sha string) CommandResult {
	return recoveryTestObject(map[string]any{"status": "observed", "release_id": "fixture-release", "program_path": "/opt/aiql/workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json", "program_sha256": sha, "risk_reducing_only": true, "transaction_authority": false, "simulation": true, "live_effect": "none"})
}

// An unreadable daily Context must not shrink Safety to the legacy one-lot
// path: the ledger's own program flattens every held lot, and the Gate and
// pause stay because nothing can reopen the schedule.
func TestSafetyWithUnreadableContextFlattensThroughTheLedgerProgram(t *testing.T) {
	for _, scenario := range []string{"owner", "sha_mismatch", "no_ledger"} {
		t.Run(scenario, func(t *testing.T) {
			f := newRecoveryFixture(t)
			if err := os.WriteFile(f.r.contextPath, []byte("{broken"), 0600); err != nil {
				t.Fatal(err)
			}
			f.active = true
			program, err := recoveryDigest(filepath.Join(f.r.paper, "workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json"))
			if err != nil {
				t.Fatal(err)
			}
			actions := []string{}
			f.override = func(command Command) (CommandResult, bool) {
				joined := strings.Join(command.Args, " ")
				if decisionCommand(command.Args, "paper-day") == "eod-safety" {
					actions = append(actions, "legacy")
					return recoveryTestObject(map[string]any{"execution_cleanup_ready": true, "reconciled": true, "simulation": true, "live_effect": "none"}), true
				}
				switch a := decisionCommand(command.Args, "paper-portfolio"); a {
				case "ledger-program":
					if strings.Contains(joined, "--task-context") {
						t.Fatal("ledger lookup took a task context")
					}
					switch scenario {
					case "owner":
						return ledgerProgramObserved(program), true
					case "sha_mismatch":
						return ledgerProgramObserved(strings.Repeat("c", 64)), true
					}
					return CommandResult{}, false
				case "exchange-date":
					return recoveryTestObject(map[string]any{"status": "resolved", "trading_date": "2026-10-02"}), true
				case "close-day", "reconcile":
					if !strings.Contains(joined, "--task-context /opt/aiql/workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json") {
						t.Fatal("close was not bound to the ledger program", joined)
					}
					actions = append(actions, a)
					return recoveryTestObject(map[string]any{"status": "reconciled", "day_lane_flat": true, "pending_order": false, "simulation": true, "live_effect": "none"}), true
				}
				return CommandResult{}, false
			}
			c, err := NewController(f.r.cfg)
			if err != nil {
				t.Fatal(err)
			}
			out, err := c.Safety(context.Background())
			want := map[string]string{"owner": "close-day,reconcile", "sha_mismatch": "legacy", "no_ledger": "legacy"}[scenario]
			if err != nil || out.Status != "safety_verified_paused" || strings.Join(actions, ",") != want || f.active || !recoveryExists(c.recovery.gate) {
				t.Fatalf("%+v %v actions=%v active=%t", out, err, actions, f.active)
			}
		})
	}
}

func TestManualSafeCloseWithoutContextClosesEveryLotThroughTheLedgerProgram(t *testing.T) {
	p := newManualSafetyFixture(t)
	_ = os.Remove(p.f.r.contextPath)
	_ = os.Remove(filepath.Join(p.c.cfg.Configuration["runtime_state_dir"], "agent-paper-runtime-context.json"))
	previous := p.f.override
	p.f.override = func(command Command) (CommandResult, bool) {
		if decisionCommand(command.Args, "paper-portfolio") == "ledger-program" {
			return ledgerProgramObserved(p.programSHA), true
		}
		return previous(command)
	}
	out, err := p.c.ManualSafeClose(context.Background())
	if p.closeCalls != 1 || p.legacyCalls != 0 || p.f.active {
		t.Fatal("manual close did not use the ledger program", out, err)
	}
	// Flattening is proven; retiring Contexts without a readable owner is
	// not, so the Gate stays.
	if !out.AllLanesFlat || !out.AccountFlat || out.ContextsRetired || !recoveryExists(p.c.recovery.gate) {
		t.Fatal(out, err)
	}
	p.assertNoEnable()
}
