package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestReleaseNewImageUsesMigrationUnknownResultProtocol(t *testing.T) {
	p, _, _ := newUpgradeFixture(t)
	image := recoveryString(p.metadata, "image_digest")
	loseUpgradeResponse(p, "release create")
	if _, err := p.d.Release(context.Background(), image); err == nil {
		t.Fatal("missing unknown reply")
	}
	saved, _ := p.d.pending()
	op := recoveryMap(saved["release_target"])
	if op["kind"] != "migration" || op["runtime_mutation_pending"] != true {
		t.Fatal("delegated release lost intent")
	}
	start := len(p.f.calls)
	if _, err := p.d.Release(context.Background(), image); err == nil {
		t.Fatal("delegated release replayed")
	}
	p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
	result, err := p.d.RecoverRelease(context.Background(), image)
	if err != nil || result["original_restored"] != true || result["resume_required"] != true {
		t.Fatal(result, err)
	}
	for _, c := range p.f.calls[start:] {
		joined := strings.Join(c.Args, " ")
		if strings.Contains(joined, "release create") || strings.Contains(joined, "activate-experimental-paper") || strings.Contains(joined, "paper-day activate") {
			t.Fatal("mutation replayed", c.Args)
		}
	}
	p.assertNoRisk(t)
}

func TestMigrationRecoveryRejectsForeignGateAndRunnableOldGeneration(t *testing.T) {
	for _, scenario := range []string{"foreign_gate", "old_generation_running", "invalid_reply"} {
		t.Run(scenario, func(t *testing.T) {
			p := newDeploymentFixture(t)
			if scenario == "invalid_reply" {
				base := p.d.cfg.Runner
				p.d.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
					result, err := base.Run(ctx, c)
					if c.Name == "docker" && strings.Contains(strings.Join(c.Args, " "), "release create") {
						return CommandResult{Stdout: []byte(`{"status":"ok"}`)}, nil
					}
					return result, err
				})
			} else {
				loseUpgradeResponse(p, "release create")
			}
			if _, err := p.d.Migrate(context.Background(), "daily-test"); err == nil {
				t.Fatal("unknown mutation accepted")
			}
			pending, _ := p.d.pending()
			if recoveryMap(pending["release_target"])["runtime_mutation_pending"] != true {
				t.Fatal("unknown mutation marker lost")
			}
			p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
			if scenario == "foreign_gate" {
				if err := os.WriteFile(p.d.gate, []byte("foreign\n"), 0600); err != nil {
					t.Fatal(err)
				}
			}
			if scenario == "old_generation_running" {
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
			}
			if scenario == "invalid_reply" {
				return
			}
			start := len(p.f.calls)
			if _, err := p.d.RecoverRelease(context.Background(), recoveryString(p.metadata, "image_digest")); err == nil {
				t.Fatal("unsafe recovery accepted")
			}
			if !recoveryExists(p.d.pendingPath) || !recoveryExists(p.d.gate) {
				t.Fatal("unknown evidence removed")
			}
			for _, c := range p.f.calls[start:] {
				if c.Name == "docker" && strings.Contains(strings.Join(c.Args, " "), "release create") {
					t.Fatal("mutation replayed")
				}
			}
		})
	}
}

func TestMigrationAndTrialUnknownOperationRecoverThroughPublicRelease(t *testing.T) {
	for _, stage := range []string{"release create", "activate-experimental-paper", "paper-day activate", "paper-trial admit", "paper-trial switch-event"} {
		t.Run(stage, func(t *testing.T) {
			p := newDeploymentFixture(t)
			base := p.d.cfg.Runner
			crashed := false
			p.d.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
				result, err := base.Run(ctx, c)
				if !crashed && c.Name == "docker" && strings.Contains(strings.Join(c.Args, " "), stage) {
					crashed = true
					target := 1
					if c.Args[target] == "-i" {
						target++
					}
					if !recoverySHA.MatchString(c.Args[target]) {
						t.Fatal("mutation not pinned", c.Args)
					}
					panic("Host died after actual mutation")
				}
				return result, err
			})
			trial := strings.HasPrefix(stage, "paper-trial")
			image := recoveryString(p.metadata, "image_digest")
			if trial {
				image = recoveryTestImage
			}
			func() {
				defer func() {
					if recover() == nil {
						t.Fatal("missing crash")
					}
				}()
				if trial {
					_, _ = p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
				} else {
					_, _ = p.d.Migrate(context.Background(), "daily-test")
				}
			}()
			if _, err := p.d.RecoverRelease(context.Background(), image); err == nil {
				t.Fatal("accepted live original process")
			}
			p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
			start := len(p.f.calls)
			result, err := p.d.RecoverRelease(context.Background(), image)
			if err != nil || result["original_restored"] != true || result["resume_required"] != true || result["timers_enabled_active"] != false {
				t.Fatal(result, err)
			}
			if recoveryExists(p.d.pendingPath) || recoveryExists(p.d.gate) {
				t.Fatal("recovery not finalized")
			}
			if !recoveryExists(filepath.Join(p.d.runtime, deploymentContexts[0])) {
				t.Fatal("original Context missing")
			}
			p.assertNoRisk(t)
			for _, c := range p.f.calls[start:] {
				joined := strings.Join(c.Args, " ")
				if strings.Contains(joined, "release create") || strings.Contains(joined, "activate-experimental-paper") || strings.Contains(joined, "paper-day activate") || strings.Contains(joined, "paper-trial admit") || strings.Contains(joined, "paper-trial switch-event") {
					t.Fatal("unknown mutation replayed", c.Args)
				}
			}
		})
	}
}

func TestReviewPlainMigrationCrashDuringMutationCannotReplay(t *testing.T) {
	for _, stage := range []string{"release create", "activate-experimental-paper", "paper-day activate"} {
		t.Run(stage, func(t *testing.T) {
			p := newDeploymentFixture(t)
			base := p.d.cfg.Runner
			crashed := false
			p.d.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
				result, err := base.Run(ctx, c)
				if !crashed && c.Name == "docker" && strings.Contains(strings.Join(c.Args, " "), stage) {
					crashed = true
					panic("simulated Host death after container mutation")
				}
				return result, err
			})
			func() {
				defer func() {
					if recover() == nil {
						t.Fatal("no injected mutation")
					}
				}()
				_, _ = p.d.Migrate(context.Background(), "daily-test")
			}()
			saved, err := p.d.pending()
			if err != nil {
				t.Fatal(err)
			}
			t.Logf("pending daily=%v tracked=%v gate=%v", saved["daily_target"] != nil, saved["release_target"] != nil || saved["host_upgrade"] != nil, recoveryExists(p.d.gate))
			p.f.calls = nil
			value, retryErr := p.d.Migrate(context.Background(), "daily-test")
			mutations := []string{}
			for _, c := range p.f.calls {
				joined := strings.Join(c.Args, " ")
				if c.Name == "docker" && (strings.Contains(joined, "release create") || strings.Contains(joined, "activate-experimental-paper") || strings.Contains(joined, "paper-day activate")) {
					mutations = append(mutations, joined)
				}
			}
			t.Logf("retry status=%v err=%v image_changes=%d repeated_mutations=%d", value["status"], retryErr, p.releases, len(mutations))
			if retryErr == nil || len(mutations) > 0 {
				t.Fatal("unknown container mutation was replayed or reported completed without generation proof")
			}
		})
	}
}

func TestReviewTrialSwitchCrashDuringMutationCannotReplay(t *testing.T) {
	for _, stage := range []string{"paper-trial admit", "paper-trial switch-event"} {
		t.Run(stage, func(t *testing.T) {
			p := newDeploymentFixture(t)
			base := p.d.cfg.Runner
			crashed := false
			p.d.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
				result, err := base.Run(ctx, c)
				if !crashed && c.Name == "docker" && strings.Contains(strings.Join(c.Args, " "), stage) {
					crashed = true
					panic("Host lost mutation reply")
				}
				return result, err
			})
			func() {
				defer func() {
					if recover() == nil {
						t.Fatal("no injected mutation")
					}
				}()
				_, _ = p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
			}()
			saved, err := p.d.pending()
			if err != nil {
				t.Fatal(err)
			}
			t.Logf("tracked=%v gate=%v", saved["release_target"] != nil || saved["host_upgrade"] != nil, recoveryExists(p.d.gate))
			p.f.calls = nil
			value, retryErr := p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
			mutations := 0
			for _, c := range p.f.calls {
				joined := strings.Join(c.Args, " ")
				if c.Name == "docker" && (strings.Contains(joined, "paper-trial admit") || strings.Contains(joined, "paper-trial switch-event") || strings.Contains(joined, "paper-day activate")) {
					mutations++
				}
			}
			t.Logf("retry status=%v err=%v applies=%d repeated_mutations=%d", value["status"], retryErr, p.applies, mutations)
			if retryErr == nil || mutations > 0 {
				t.Fatal("unknown Trial mutation was replayed or marked complete without generation proof")
			}
		})
	}
}
