package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestDeploymentRetirementConfigurationNeverClaimsObservedTrading(t *testing.T) {
	p := newDeploymentFixture(t)
	for attempt := 0; attempt < 2; attempt++ {
		result, err := p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
		if err != nil || result["configured"] != true || result["runtime_started"] != "not_observed" || result["full_cycle_completed"] != "not_observed" || result["live_effect"] != "none" || result["idempotent_replay"] != (attempt == 1) {
			t.Fatal("configuration was reported as observed trading", result, err)
		}
	}
	if p.applies != 1 || p.records != 1 {
		t.Fatal("configuration replay repeated effects", p.applies, p.records)
	}
}

func TestDeploymentRetirementRestoresInterruptedProbe(t *testing.T) {
	p := newDeploymentFixture(t)
	before, err := p.d.snapshot(context.Background(), false)
	if err != nil {
		t.Fatal(err)
	}
	if err = p.d.savePending(before); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(p.d.runtime, deploymentContexts[0])
	if err = os.Rename(path, path+".switch-probe"); err != nil {
		t.Fatal(err)
	}
	if err = p.d.restoreConfiguration(context.Background(), before, nil, false); err != nil {
		t.Fatal(err)
	}
	after, err := p.d.snapshot(context.Background(), false)
	if err != nil || !recoveryEqual(before, after) || recoveryExists(path+".switch-probe") {
		t.Fatal("interrupted probe was not restored", err)
	}
}

func TestDeploymentRetirementFailedRollbackNeverClaimsRestored(t *testing.T) {
	p := newDeploymentFixture(t)
	base := p.d.cfg.Runner
	applyCalls := 0
	p.d.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
		if c.Name == p.d.cfg.HostControl && len(c.Args) > 0 && c.Args[0] == "apply-paper-configuration" {
			applyCalls++
			return CommandResult{ExitCode: 1}, nil
		}
		return base.Run(ctx, c)
	})
	value, err := p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
	if err == nil || value["original_restored"] != false || applyCalls != 2 || !recoveryExists(p.d.pendingPath) || !recoveryExists(p.d.gate) {
		t.Fatal("failed rollback claimed restoration or lost recovery intent", value, err, applyCalls)
	}
	p.assertNoRisk(t)
}

func TestDeploymentRetirementVersionedAliasAndNestedLinkBoundaries(t *testing.T) {
	for _, scenario := range []string{"canonical", "foreign", "nested"} {
		t.Run(scenario, func(t *testing.T) {
			p := newDeploymentFixture(t)
			alias := p.d.paper
			target := filepath.Join(p.d.cfg.Root, "operational")
			if scenario == "foreign" {
				target = filepath.Join(p.d.cfg.Root, "unexpected")
			}
			// Every rename/symlink stays in the private test root.
			if relative, err := filepath.Rel(p.d.cfg.Root, target); err != nil || strings.HasPrefix(relative, "..") {
				t.Fatal("invalid private fixture root")
			}
			if err := os.Rename(alias, target); err != nil {
				t.Fatal(err)
			}
			if err := os.Symlink(target, alias); err != nil {
				t.Skipf("directory symlinks unavailable: %v", err)
			}
			before, err := p.d.snapshot(context.Background(), false)
			if scenario == "foreign" {
				if err == nil {
					t.Fatal("foreign paper storage alias accepted")
				}
				return
			}
			if err != nil || p.d.paper != target || p.d.runtime != filepath.Join(target, "runtime") {
				t.Fatal("canonical alias was not normalized", err)
			}
			if scenario == "nested" {
				path := filepath.Join(p.d.runtime, deploymentContexts[0])
				alternate := filepath.Join(p.d.runtime, "other.json")
				if err = os.Rename(path, alternate); err != nil {
					t.Fatal(err)
				}
				if err = os.Symlink(alternate, path); err != nil {
					t.Fatal(err)
				}
				if _, err = p.d.snapshot(context.Background(), false); err == nil {
					t.Fatal("nested context symlink accepted")
				}
				return
			}
			if err = p.d.savePending(before); err != nil {
				t.Fatal(err)
			}
			if err = p.d.restoreConfiguration(context.Background(), before, nil, false); err != nil {
				t.Fatal(err)
			}
			after, err := p.d.snapshot(context.Background(), false)
			if err != nil || !recoveryEqual(before, after) {
				t.Fatal("canonical alias snapshot did not survive restore", err)
			}
		})
	}
}

func TestDeploymentRetirementUnknownBrokerCannotBeRetriedAsFlat(t *testing.T) {
	p := newDeploymentFixture(t)
	before, err := os.ReadFile(p.f.r.contextPath)
	if err != nil {
		t.Fatal(err)
	}
	restore := p.positionAtPause()
	if _, err = p.d.Migrate(context.Background(), "daily-test"); err == nil {
		t.Fatal("unsafe first observation accepted")
	}
	restore()
	p.f.positions = 0
	_, err = p.d.Migrate(context.Background(), "daily-test")
	after, readErr := os.ReadFile(p.f.r.contextPath)
	if err == nil || readErr != nil || string(before) != string(after) || p.releases != 0 || !recoveryExists(p.d.gate) || !recoveryExists(p.d.pendingPath) {
		t.Fatal("retry discarded unknown Broker state", err, readErr, p.releases)
	}
	p.assertNoRisk(t)
}

func TestDeploymentRetirementPausedReplayRechecksIdleAndLive(t *testing.T) {
	for _, scenario := range []string{"service", "live"} {
		t.Run(scenario, func(t *testing.T) {
			p := newDeploymentFixture(t)
			p.paused()
			key := "daily-test/paused-validation-2026-10-01"
			if _, err := p.d.Migrate(context.Background(), key); err != nil {
				t.Fatal(err)
			}
			releases := p.releases
			p.f.override = func(c Command) (CommandResult, bool) {
				if scenario == "live" && c.Name == "docker" && len(c.Args) > 0 && c.Args[0] == "inspect" && c.Args[len(c.Args)-1] == "aiql-live" {
					return CommandResult{Stdout: []byte("running")}, true
				}
				result, ok := p.run(c)
				if scenario == "service" && ok && c.Name == "systemctl" && len(c.Args) > 0 && c.Args[0] == "show" {
					blocks := strings.Split(string(result.Stdout), "\n\n")
					for i, block := range blocks {
						if strings.HasPrefix(block, "Id=aiql-portfolio-paper-tick.service\n") {
							blocks[i] = strings.Replace(block, "ActiveState=inactive", "ActiveState=active", 1)
						}
					}
					result.Stdout = []byte(strings.Join(blocks, "\n\n"))
				}
				return result, ok
			}
			_, err := p.d.Migrate(context.Background(), key)
			if err == nil || p.releases != releases {
				t.Fatal("paused replay skipped fresh terminal checks", scenario, err, p.releases)
			}
			p.assertNoRisk(t)
		})
	}
}

func TestDeploymentRetirementInterruptedPausedRepairChecksLiveBeforeRestore(t *testing.T) {
	p := newDeploymentFixture(t)
	p.paused()
	p.crash = "release"
	key := "daily-test/paused-repair-2026-10-01"
	func() {
		defer func() {
			if recover() == nil {
				t.Fatal("expected interruption")
			}
		}()
		_, _ = p.d.Migrate(context.Background(), key)
	}()
	if !recoveryExists(p.d.pendingPath) {
		t.Fatal("missing durable migration intent")
	}
	releases := p.releases
	p.f.override = func(c Command) (CommandResult, bool) {
		if c.Name == "docker" && len(c.Args) > 0 && c.Args[0] == "inspect" && c.Args[len(c.Args)-1] == "aiql-live" {
			return CommandResult{Stdout: []byte("running")}, true
		}
		return p.run(c)
	}
	_, err := p.d.Migrate(context.Background(), key)
	if err == nil || p.releases != releases || !recoveryExists(p.d.gate) || !recoveryExists(p.d.pendingPath) {
		t.Fatal("Live isolation did not stop restoration", err, p.releases)
	}
	p.assertNoRisk(t)
}
