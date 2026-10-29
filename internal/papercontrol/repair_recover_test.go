package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func crashRepairAfter(p *repairFixture, stage string) {
	crashed := false
	if stage == "apply-paper-image" {
		// The image apply is Go-native now: the crash follows the fixture's apply.
		base := applyPaper
		applyPaper = func(d *Deployment, ctx context.Context, image string, configurationOnly bool) error {
			err := base(d, ctx, image, configurationOnly)
			if !crashed {
				crashed = true
				panic("Host died after actual repair mutation")
			}
			return err
		}
		p.f.t.Cleanup(func() { applyPaper = base })
	} else {
		base := p.f.r.cfg.Runner
		p.f.r.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
			result, err := base.Run(ctx, c)
			if !crashed && strings.Contains(strings.Join(append([]string{c.Name}, c.Args...), " "), stage) {
				crashed = true
				if c.Name == "docker" && !recoverySHA.MatchString(c.Args[1]) {
					p.f.t.Fatal("mutation not pinned", c.Args)
				}
				panic("Host died after actual repair mutation")
			}
			return result, err
		})
	}
	func() {
		defer func() {
			if recover() == nil {
				p.f.t.Fatal("missing injected crash")
			}
		}()
		_, _ = p.execute()
	}()
}
func (p *repairFixture) recoverRequest() string {
	return p.request(recoveryObject{"mode": "recover-repair", "issued_at": p.f.now.Add(-time.Second).Format(time.RFC3339Nano), "expires_at": p.f.now.Add(5 * time.Minute).Format(time.RFC3339Nano)})
}
func TestRepairRecoveryResolvesPairedLostActivationReplyWithoutReplay(t *testing.T) {
	p := newRepairFixture(t)
	crashRepairAfter(p, "paper-day activate")
	_, err := p.execute()
	recoveryWantCode(t, err, "repair_release_terminal_unknown")
	if _, err = p.f.r.Execute(context.Background(), p.recoverRequest()); err == nil {
		t.Fatal("live original process accepted")
	}
	p.f.r.repairProcessStopped = func(recoveryObject) (bool, error) { return true, nil }
	p.f.now = p.f.now.Add(5 * time.Hour) // next day: only the fresh recovery lease changes
	start := len(p.f.calls)
	result, err := p.f.r.Execute(context.Background(), p.recoverRequest())
	if err != nil || result["status"] != "portfolio_repaired_paused" || p.closeCalls != 1 || p.releases != 2 {
		t.Fatal(result, err, p.closeCalls, p.releases)
	}
	if recoveryExists(filepath.Join(p.f.r.host, "portfolio-repair.pending.json")) {
		t.Fatal("completed repair marker remains")
	}
	p.assertPausedAndGate(t)
	status, reconcile := false, false
	for _, c := range p.f.calls[start:] {
		joined := strings.Join(c.Args, " ")
		status = status || strings.Contains(joined, "execution-status")
		reconcile = reconcile || strings.Contains(joined, "execution-reconcile")
		if strings.Contains(joined, "release create") || strings.Contains(joined, "activate-experimental-paper") || strings.Contains(joined, "paper-day activate") {
			t.Fatal("unknown admission replayed", c.Args)
		}
	}
	if !status || !reconcile {
		t.Fatal("original order terminal not refreshed")
	}
}
func TestRepairRecoveryCanReplaceAlreadyStoppedCurrentGeneration(t *testing.T) {
	p := newRepairFixture(t)
	crashRepairAfter(p, "paper-day activate")
	p.f.r.repairProcessStopped = func(recoveryObject) (bool, error) { return true, nil }
	p.f.override = func(c Command) (CommandResult, bool) {
		result, ok := p.run(c)
		if c.Name == "docker" && len(c.Args) > 2 && c.Args[2] == "{{.Id}}|{{.State.Running}}" && p.releases == 1 {
			result.Stdout = []byte(strings.ReplaceAll(string(result.Stdout), "|true", "|false"))
		}
		return result, ok
	}
	result, err := p.f.r.Execute(context.Background(), p.recoverRequest())
	if err != nil || result["status"] != "portfolio_repaired_paused" || p.closeCalls != 1 {
		t.Fatal(result, err)
	}
	p.assertPausedAndGate(t)
}
func TestRepairRecoveryRestoresUnpairedSourceAndClosesOnlyOriginalOrder(t *testing.T) {
	for _, stage := range []string{"apply-paper-image", "release create", "activate-experimental-paper"} {
		t.Run(stage, func(t *testing.T) {
			p := newRepairFixture(t)
			crashRepairAfter(p, stage)
			start := len(p.f.calls)
			p.f.r.repairProcessStopped = func(recoveryObject) (bool, error) { return true, nil }
			result, err := p.f.r.Execute(context.Background(), p.recoverRequest())
			if err != nil || result["status"] != "portfolio_repair_original_restored_paused" || p.closeCalls != 1 || p.f.image != recoveryTestImage {
				t.Fatal(result, err)
			}
			if recoveryExists(filepath.Join(p.f.r.host, "portfolio-repair.pending.json")) {
				t.Fatal("verified original recovery intent remains")
			}
			p.assertPausedAndGate(t)
			for _, c := range p.f.calls[start:] {
				joined := strings.Join(c.Args, " ")
				if strings.Contains(joined, "release create") || strings.Contains(joined, "activate-experimental-paper") || strings.Contains(joined, "paper-day activate") {
					t.Fatal("unknown mutation replayed", c.Args)
				}
			}
		})
	}
}

func TestRepairUnpairedChangedLedgerOrAuthorityRemainsBoundedBlocked(t *testing.T) {
	for _, scenario := range []string{"ledger", "authorization", "source_admission"} {
		t.Run(scenario, func(t *testing.T) {
			p := newRepairFixture(t)
			crashRepairAfter(p, "release create")
			p.f.r.repairProcessStopped = func(recoveryObject) (bool, error) { return true, nil }
			switch scenario {
			case "ledger":
				p.ledger["revision"] = 2
				p.appendLedger()
			case "authorization":
				p.f.write("paper/workspace/execution/authorizations/"+p.dayID+".json", []byte("changed"))
			case "source_admission":
				p.f.override = func(c Command) (CommandResult, bool) {
					if strings.Contains(strings.Join(c.Args, " "), "release verify --release-id fixture-release") {
						return recoveryTestObject(recoveryObject{"status": "ok", "data": recoveryObject{"state": "draft"}}), true
					}
					return p.run(c)
				}
			}
			result, err := p.f.r.Execute(context.Background(), p.recoverRequest())
			if err == nil || result["status"] != "repair_recovery_blocked" || p.closeCalls != 0 || p.releases != 2 || !recoveryExists(filepath.Join(p.f.r.host, "portfolio-repair.pending.json")) {
				t.Fatal(result, err, p.closeCalls, p.releases)
			}
			p.assertPausedAndGate(t)
		})
	}
}
func TestRepairExternalCallsNeverHoldIndependentSafetyLock(t *testing.T) {
	p := newRepairFixture(t)
	p.f.before = func(c Command) {
		if c.Name == "docker" && len(c.Args) > 0 && c.Args[0] == "exec" && p.f.locks.Owned(filepath.Join(p.f.r.host, "agent-paper-safety.lock")) {
			t.Fatal("slow external operation blocks independent Safety", c.Args)
		}
	}
	if _, err := p.execute(); err != nil {
		t.Fatal(err)
	}
}
func TestRepairFinalCleanupKeepsIntentWhenIndependentSafetyChangesGate(t *testing.T) {
	p := newRepairFixture(t)
	// The final Safety lock is the last one taken; the Gate changes while it is
	// being acquired, after every earlier guard passed.
	taken := 0
	p.f.locks.onLock = func(path string) {
		if filepath.Base(path) == "agent-paper-safety.lock" {
			if taken++; taken == 3 {
				_ = os.WriteFile(p.f.r.gate, []byte("foreign safety changed after closure"), 0600)
			}
		}
	}
	_, err := p.execute()
	if err == nil || !recoveryExists(filepath.Join(p.f.r.host, "portfolio-repair.pending.json")) || p.f.active {
		t.Fatal("foreign Gate finalized", err)
	}
}
func TestRepairRecoveryRejectsChangedIdentityGateScopeAndLiveGeneration(t *testing.T) {
	for _, scenario := range []string{"foreign_gate", "same_bytes_new_gate", "old_generation_running", "ledger_scope_changed", "identity_changed", "admission_unknown"} {
		t.Run(scenario, func(t *testing.T) {
			p := newRepairFixture(t)
			crashRepairAfter(p, "paper-day activate")
			p.f.r.repairProcessStopped = func(recoveryObject) (bool, error) { return true, nil }
			request := p.recoverRequest()
			switch scenario {
			case "foreign_gate":
				_ = os.WriteFile(p.f.r.gate, []byte("foreign"), 0600)
			case "same_bytes_new_gate":
				info, _ := os.Stat(p.f.r.gate)
				raw, _ := os.ReadFile(p.f.r.gate)
				tmp := p.f.r.gate + ".replacement"
				_ = os.WriteFile(tmp, raw, 0600)
				_ = os.Chtimes(tmp, info.ModTime(), info.ModTime())
				if err := os.Rename(tmp, p.f.r.gate); err != nil {
					t.Fatal(err)
				}
			case "old_generation_running":
				p.f.override = func(c Command) (CommandResult, bool) {
					if c.Name == "docker" && c.Args[0] == "ps" {
						for _, arg := range c.Args {
							if strings.HasPrefix(arg, "id=") {
								return CommandResult{Stdout: []byte(strings.TrimPrefix(arg, "id=") + "|running")}, true
							}
						}
					}
					return p.run(c)
				}
			case "ledger_scope_changed":
				recoveryMap(p.ledger["pending_order_intent"])["client_order_id"] = "foreign"
				p.appendLedger()
			case "identity_changed":
				request = p.request(recoveryObject{"mode": "recover-repair", "client_order_id": "agent-paper-20260930-day-entry-1"})
			case "admission_unknown":
				p.admitted = false
			}
			_, err := p.f.r.Execute(context.Background(), request)
			if err == nil || p.closeCalls != 0 || !recoveryExists(p.f.r.gate) || !recoveryExists(filepath.Join(p.f.r.host, "portfolio-repair.pending.json")) {
				t.Fatal("unsafe recovery", err)
			}
		})
	}
}
