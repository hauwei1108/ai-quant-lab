package papercontrol

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

type manualSafetyFixture struct {
	f                                                                                                     *recoveryFixture
	c                                                                                                     *Controller
	closeCalls, legacyCalls, proofs, stops                                                                int
	activeProducer, stuckProducer, disableFailure, closeFailure, legacyFailure, ledgerHeld, ledgerPending bool
	afterClose                                                                                            func()
	programPath, programSHA, owner                                                                        string
}

func newManualSafetyFixture(t *testing.T) *manualSafetyFixture {
	t.Helper()
	f := newRecoveryFixture(t)
	f.active = true
	p := &manualSafetyFixture{f: f, owner: "fixture-portfolio"}
	cfg := f.r.cfg
	cfg.Configuration = map[string]string{"runtime_state_dir": filepath.Join(cfg.Root, "mirror")}
	cfg.Sleep = func(context.Context, time.Duration) error { return fail("isolated_wait_end") }
	var err error
	p.c, err = NewController(cfg)
	if err != nil {
		t.Fatal(err)
	}
	previousInstall := hostBrokerInstall
	hostBrokerInstall = func(context.Context, Config, string) (map[string]any, error) {
		if !recoveryExists(p.c.recovery.gate) {
			p.f.t.Fatal("Broker setup preceded Gate")
		}
		return map[string]any{}, nil
	}
	t.Cleanup(func() { hostBrokerInstall = previousInstall })
	raw, err := os.ReadFile(f.r.contextPath)
	if err != nil {
		t.Fatal(err)
	}
	f.write("mirror/agent-paper-runtime-context.json", raw)
	p.programPath = filepath.Join(f.r.paper, "workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json")
	program := recoveryCanonical(recoveryObject{"task_id": p.owner, "operational_release_id": "fixture-release", "exact_image_digest": f.image})
	f.write("paper/workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json", program)
	p.programSHA = recoveryHash(program)
	p.brokerContext()
	f.override = p.run
	return p
}
func (p *manualSafetyFixture) brokerContext() {
	p.f.write("paper/workspace/automation/agent-paper-broker-context.json", recoveryCanonical(recoveryObject{"task_id": p.owner, "mode": "simulation", "status": "active", "test_only": true, "products": []any{"TMF"}, "trading": true, "execution_authorization_ttl_minutes": 15}))
}
func (p *manualSafetyFixture) run(command Command) (CommandResult, bool) {
	if p.f.locks.held[filepath.Join(p.c.cfg.StateDir, "agent-paper-safety.lock")] > 0 {
		p.f.t.Fatal("manual safety held safety mutex during external operation", command.Name)
	}
	if command.Name == "systemctl" {
		if command.Args[0] == "disable" {
			if !recoveryExists(p.c.recovery.gate) {
				p.f.t.Fatal("pause preceded new-risk Gate")
			}
			if p.disableFailure {
				return CommandResult{ExitCode: 1}, true
			}
			for _, unit := range command.Args {
				if recoveryHas(recoveryPortfolioTimers, unit) {
					p.f.active = false
				}
				if recoveryHas(recoveryTrialTimers, unit) {
					p.f.trial = false
				}
			}
			return CommandResult{}, true
		}
		if command.Args[0] == "stop" {
			p.stops++
			if !p.stuckProducer {
				p.activeProducer = false
			}
			return CommandResult{}, true
		}
		if command.Args[0] == "show" {
			var blocks []string
			for _, unit := range command.Args[1 : len(command.Args)-1] {
				state, file, job := "inactive", "disabled", "0"
				if strings.HasSuffix(unit, ".timer") && (p.f.active && recoveryHas(recoveryPortfolioTimers, unit) || p.f.trial && recoveryHas(recoveryTrialTimers, unit)) {
					state, file = "active", "enabled"
				}
				if unit == "aiql-portfolio-paper-tick.service" && p.activeProducer {
					state, job = "activating", "42/start"
				}
				blocks = append(blocks, fmt.Sprintf("Id=%s\nLoadState=loaded\nUnitFileState=%s\nActiveState=%s\nJob=%s\nInvocationID=private", unit, file, state, job))
			}
			return CommandResult{Stdout: []byte(strings.Join(blocks, "\n\n"))}, true
		}
	}
	switch decisionCommand(command.Args, "paper-portfolio") {
	case "close-all":
		p.closeCalls++
		if !recoveryExists(p.c.recovery.gate) {
			p.f.t.Fatal("reduction preceded Gate")
		}
		if p.afterClose != nil {
			p.afterClose()
		}
		if p.closeFailure {
			return CommandResult{ExitCode: 1}, true
		}
		return recoveryTestObject(recoveryObject{"status": "portfolio_flat", "all_lanes_flat": true, "day_lane_flat": true, "multi_day_held": false, "pending_order": false, "risk_reducing_only": true, "simulation": true, "live_effect": "none", "program_sha256": p.programSHA}), true
	case "flat-proof":
		p.proofs++
		return recoveryTestObject(recoveryObject{"status": "observed", "ledger_initialized": true, "ledger_revision": 8, "day_lane_flat": true, "multi_day_held": p.ledgerHeld, "pending_order": p.ledgerPending, "simulation": true, "transaction_authority": false, "live_effect": "none"}), true
	}
	if decisionCommand(command.Args, "paper-day") == "eod-safety" {
		p.legacyCalls++
		value := recoveryTestObject(recoveryObject{"execution_cleanup_ready": !p.legacyFailure, "was_open": true, "flattened": true, "reconciled": true, "simulation": true, "live_effect": "none"})
		if p.legacyFailure {
			value.ExitCode = 1
		}
		return value, true
	}
	return CommandResult{}, false
}
func (p *manualSafetyFixture) contextExists() bool {
	return recoveryExists(p.f.r.contextPath) || recoveryExists(filepath.Join(p.c.cfg.Configuration["runtime_state_dir"], "agent-paper-runtime-context.json"))
}
func (p *manualSafetyFixture) assertNoEnable() {
	p.f.t.Helper()
	for _, command := range p.f.calls {
		if command.Name == "systemctl" && len(command.Args) > 0 && command.Args[0] == "enable" {
			p.f.t.Fatal("manual safety enabled trading")
		}
	}
}

func TestManualSafeCloseRetiresOnlyAfterFullProofAndPermitsReplayAdmission(t *testing.T) {
	for _, active := range []bool{true, false} {
		t.Run(fmt.Sprint(active), func(t *testing.T) {
			p := newManualSafetyFixture(t)
			p.f.active = active
			p.activeProducer = active
			out, err := p.c.ManualSafeClose(context.Background())
			if err != nil || out.Status != "manual_safe_close_verified" || !out.AllLanesFlat || !out.AccountFlat || !out.OrdersVerified || !out.ConsumersStopped || !out.ContextsRetired || p.contextExists() || recoveryExists(p.c.recovery.gate) || recoveryExists(p.c.recovery.brokerContext) || p.f.active {
				t.Fatal(out, err)
			}
			if p.closeCalls != 1 || p.proofs != 2 || p.stops != map[bool]int{true: 1, false: 0}[active] {
				t.Fatal("full proof/stop missing", p.closeCalls, p.proofs, p.stops)
			}
			if _, err = p.c.replayGuard(context.Background(), p.f.image, false); err != nil {
				t.Fatal("safe-close left Replay impossible", err)
			}
			if !recoveryExists(p.programPath) {
				t.Fatal("retirement deleted immutable Program artifact")
			}
			p.assertNoEnable()
		})
	}
}
func TestManualSafeCloseKeepsContextAndGateOnUnknownOrForeignState(t *testing.T) {
	for _, scenario := range []string{"multi_held", "pending_ledger", "orders_unknown", "position_unknown", "close_failed", "pause_failed", "producer_active", "orphan_runtime", "foreign_gate", "context_changed", "program_changed", "foreign_broker"} {
		t.Run(scenario, func(t *testing.T) {
			p := newManualSafetyFixture(t)
			switch scenario {
			case "multi_held":
				p.ledgerHeld = true
			case "pending_ledger":
				p.ledgerPending = true
			case "orders_unknown":
				p.f.unknown = 1
			case "position_unknown":
				p.f.positions = 1
			case "close_failed":
				p.closeFailure = true
			case "pause_failed":
				p.disableFailure = true
			case "producer_active":
				p.activeProducer, p.stuckProducer = true, true
			case "orphan_runtime":
				p.f.write("host/runtime-command.pending.json", recoveryCanonical(runtimeCommandIntent{SchemaVersion: 1, InvocationID: strings.Repeat("c", 32), ContainerID: strings.Repeat("d", 64), Action: "open", IssuedAt: p.f.now}))
			case "foreign_gate":
				p.f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("foreign"))
			case "context_changed":
				p.afterClose = func() { p.f.write("paper/runtime/agent-paper-runtime-context.json", []byte(`{"foreign":true}`)) }
			case "program_changed":
				p.afterClose = func() { _ = os.WriteFile(p.programPath, []byte(`{"foreign":true}`), 0600) }
			case "foreign_broker":
				p.owner = "foreign"
				p.brokerContext()
			}
			out, err := p.c.ManualSafeClose(context.Background())
			if err == nil || out.ContextsRetired || out.Status != "manual_safe_close_partial" || !p.contextExists() || !recoveryExists(p.c.recovery.gate) {
				t.Fatal(scenario, out, err)
			}
			if p.closeCalls != 1 {
				t.Fatal("safety prerequisite suppressed existing reduce-only path", scenario)
			}
			if scenario != "pause_failed" && p.f.active {
				t.Fatal("unsafe result kept timers active")
			}
			p.assertNoEnable()
		})
	}
}
func TestManualSafeCloseTrialAndMissingContextKeepCanonicalEvidenceBoundary(t *testing.T) {
	for _, scenario := range []string{"trial", "missing_context_flat_but_failed"} {
		t.Run(scenario, func(t *testing.T) {
			p := newManualSafetyFixture(t)
			_ = os.Remove(p.f.r.contextPath)
			_ = os.Remove(filepath.Join(p.c.cfg.Configuration["runtime_state_dir"], "agent-paper-runtime-context.json"))
			if scenario == "trial" {
				p.owner = "trial-task"
				p.brokerContext()
				value := recoveryCanonical(recoveryObject{"trial_context_schema_version": 1, "task_id": p.owner, "mode": "paper", "status": "active", "exact_image_digest": p.f.image})
				for _, path := range p.c.trialContextPaths() {
					_ = os.MkdirAll(filepath.Dir(path), 0700)
					_ = os.WriteFile(path, value, 0600)
				}
				p.f.trial = true
			} else {
				p.legacyFailure = true
			}
			out, err := p.c.ManualSafeClose(context.Background())
			if p.legacyCalls != 1 || p.closeCalls != 0 || p.f.active || p.f.trial {
				t.Fatal("wrong manual reduction scope", out, err)
			}
			if scenario == "trial" {
				if err != nil || !out.ContextsRetired || recoveryExists(p.c.recovery.gate) {
					t.Fatal(out, err)
				}
				for _, path := range p.c.trialContextPaths() {
					if recoveryExists(path) {
						t.Fatal("Trial Context remained")
					}
				}
			} else if err == nil || out.ContextsRetired || out.Status != "manual_safe_close_partial" || !recoveryExists(p.c.recovery.gate) {
				t.Fatal("flat Broker hid canonical evidence failure", out, err)
			}
		})
	}
}

func TestManualSafeCloseRetirementProofDeadlineIsBounded(t *testing.T) {
	p := newManualSafetyFixture(t)
	cfg := p.c.cfg
	observed := false
	cfg.Runner = recoveryTestRunner(func(ctx context.Context, command Command) (CommandResult, error) {
		if p.f.locks.Owned(filepath.Join(cfg.StateDir, "control.lock")) {
			deadline, ok := ctx.Deadline()
			if !ok || time.Until(deadline) > 2*time.Second {
				t.Fatal("retirement held control mutex without bounded external proof")
			}
			if decisionCommand(command.Args, "paper-portfolio") == "flat-proof" {
				observed = true
				return CommandResult{}, context.DeadlineExceeded
			}
		}
		return p.f.run(ctx, command)
	})
	var err error
	p.c, err = NewController(cfg)
	if err != nil {
		t.Fatal(err)
	}
	out, err := p.c.ManualSafeClose(context.Background())
	if err == nil || !observed || out.ContextsRetired || !p.contextExists() || !recoveryExists(p.c.recovery.gate) {
		t.Fatal("timed-out retirement removed Context or Gate", out, err)
	}
}
