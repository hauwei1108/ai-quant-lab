package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func loseUpgradeResponse(p *deploymentFixture, stage string) {
	base := p.d.cfg.Runner
	lost := false
	p.d.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
		result, err := base.Run(ctx, c)
		if !lost && strings.Contains(strings.Join(c.Args, " "), stage) {
			lost = true
			if c.Name == "docker" {
				target := 1
				if c.Args[target] == "-i" {
					target++
				}
				if !recoverySHA.MatchString(c.Args[target]) {
					p.f.t.Fatal("mutation was not pinned to immutable container", c.Args)
				}
			}
			return result, context.DeadlineExceeded
		}
		return result, err
	})
}
func TestPairedRecoveryResolvesExpiredRequestWithoutReplayingUnknownMutation(t *testing.T) {
	for _, stage := range []string{"release create", "paper-day activate"} {
		t.Run(stage, func(t *testing.T) {
			p, host, raw := newUpgradeFixture(t)
			loseUpgradeResponse(p, stage)
			if _, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw); err == nil {
				t.Fatal("missing lost response")
			}
			if _, err := p.d.RecoverUpgrade(context.Background(), host.bundle, host.config, raw); err == nil {
				t.Fatal("original process still alive")
			}
			p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
			p.f.now = p.f.now.Add(time.Hour)
			start := len(p.f.calls)
			result, err := p.d.RecoverUpgrade(context.Background(), host.bundle, host.config, raw)
			if err != nil || result["status"] != "paper_upgrade_recovered_paused" || result["resume_required"] != true || result["target_retained"] != (stage == "paper-day activate") || !recoveryEqual(result["target"], upgradeDerivedTarget(p)) {
				t.Fatal(result, err)
			}
			if recoveryExists(p.d.pendingPath) || recoveryExists(p.d.gate) || recoveryExists(filepath.Join(p.d.cfg.StateDir, "host-control-install.pending.json")) {
				t.Fatal("resolved operation not finalized")
			}
			p.assertNoRisk(t)
			for _, c := range p.f.calls[start:] {
				joined := strings.Join(c.Args, " ")
				if strings.Contains(joined, "release create") || strings.Contains(joined, "activate-experimental-paper") || strings.Contains(joined, "paper-day activate") {
					t.Fatal("unknown admission replayed", c.Args)
				}
			}
		})
	}
}
func TestPairedRecoveryRefusesUnverifiedDerivedTargetWithoutTouchingHeldOperation(t *testing.T) {
	p, host, raw := newUpgradeFixture(t)
	loseUpgradeResponse(p, "release create")
	if _, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw); err == nil {
		t.Fatal("missing lost response")
	}
	p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
	// Every artifact still verifies, but prepared.json names other Context bytes.
	p.metadata["context_reference"] = recoveryObject{"path": recoveryMap(p.metadata["context_reference"])["path"], "sha256": strings.Repeat("e", 64)}
	if err := repairWrite(filepath.Join(p.d.dailyCandidates, "daily-test/prepared.json"), recoveryCanonical(p.metadata)); err != nil {
		t.Fatal(err)
	}
	releases, calls := p.releases, len(p.f.calls)
	_, err := p.d.RecoverUpgrade(context.Background(), host.bundle, host.config, raw)
	recoveryWantCode(t, err, "paper_daily_reference_changed")
	if p.releases != releases || !recoveryExists(p.d.gate) || !recoveryExists(p.d.pendingPath) {
		t.Fatal("refused recovery touched the held operation")
	}
	for _, c := range p.f.calls[calls:] {
		if c.Name == "docker" || c.Name == "systemctl" && recoveryHas([]string{"enable", "disable", "start", "stop", "daemon-reload"}, c.Args[0]) {
			t.Fatal("refused recovery ran a mutation", c.Name, c.Args)
		}
	}
}
func TestPairedRecoveryRejectsReplacementGateWithSameBytesAndMtime(t *testing.T) {
	p, host, raw := newUpgradeFixture(t)
	loseUpgradeResponse(p, "release create")
	_, _ = p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
	info, _ := os.Stat(p.d.gate)
	data, _ := os.ReadFile(p.d.gate)
	tmp, err := os.CreateTemp(filepath.Dir(p.d.gate), "foreign-")
	if err != nil {
		t.Fatal(err)
	}
	name := tmp.Name()
	_, _ = tmp.Write(data)
	_ = tmp.Close()
	_ = os.Chtimes(name, info.ModTime(), info.ModTime())
	if err = os.Rename(name, p.d.gate); err != nil {
		t.Fatal(err)
	}
	p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
	releases := p.releases
	_, err = p.d.RecoverUpgrade(context.Background(), host.bundle, host.config, raw)
	recoveryWantCode(t, err, "safety_gate_changed")
	if p.releases != releases || !recoveryExists(p.d.gate) {
		t.Fatal("foreign Gate overwritten")
	}
}
func TestReleaseImageOnlyRecoveryProvesZeroWithoutInventingContext(t *testing.T) {
	p, _, _ := newUpgradeFixture(t)
	p.paused()
	_ = os.Remove(p.f.r.contextPath)
	base := applyPaper
	lost := false
	applyPaper = func(d *Deployment, ctx context.Context, image string, configurationOnly bool) error {
		err := base(d, ctx, image, configurationOnly)
		if !lost && !configurationOnly {
			lost = true
			return unsafeDeployment("paper_release_terminal_unknown")
		}
		return err
	}
	t.Cleanup(func() { applyPaper = base })
	target := recoveryString(p.metadata, "image_digest")
	if _, err := p.d.Release(context.Background(), target); err == nil {
		t.Fatal("missing lost response")
	}
	p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
	result, err := p.d.RecoverRelease(context.Background(), target)
	if err != nil || result["status"] != "image_only_restored_paused" || result["current_context"] != "absent" || result["canonical_reconciled"] != false || result["paper_was_active"] != false || recoveryExists(p.f.r.contextPath) {
		t.Fatal(result, err)
	}
	p.assertNoRisk(t)
}

// The image mutation removes the container before it creates the next one. A
// mutation that failed in between leaves no Paper container at all; the formal
// recovery must still rebuild the prior image instead of failing on the
// container it cannot find.
func TestReleaseRecoveryRebuildsThePriorImageWhenTheMutationLeftNoContainer(t *testing.T) {
	p, _, _ := newUpgradeFixture(t)
	p.paused()
	base := applyPaper
	lost := false
	applyPaper = func(d *Deployment, ctx context.Context, image string, configurationOnly bool) error {
		err := base(d, ctx, image, configurationOnly)
		if !lost && !configurationOnly {
			lost = true
			return unsafeDeployment("paper_release_terminal_unknown")
		}
		return err
	}
	t.Cleanup(func() { applyPaper = base })
	target := recoveryString(p.metadata, "image_digest")
	if _, err := p.d.Release(context.Background(), target); err == nil {
		t.Fatal("missing lost response")
	}
	absent := true
	previous := p.f.override
	p.f.override = func(c Command) (CommandResult, bool) {
		if absent && c.Name == "docker" && len(c.Args) > 0 && c.Args[0] == "inspect" && c.Args[len(c.Args)-1] == p.d.cfg.Paper {
			return CommandResult{ExitCode: 1, Stderr: []byte("Error: No such object")}, true
		}
		if absent && c.Name == "docker" && len(c.Args) > 0 && c.Args[0] == "ps" {
			return CommandResult{}, true
		}
		return previous(c)
	}
	applyPaper = func(d *Deployment, ctx context.Context, image string, configurationOnly bool) error {
		if image != recoveryTestImage {
			t.Fatal("recovery rebuilt an image other than the prior one", image)
		}
		absent = false
		return base(d, ctx, image, configurationOnly)
	}
	p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
	releases := p.releases
	result, err := p.d.RecoverRelease(context.Background(), target)
	if err != nil || result["paper_was_active"] != false || p.releases != releases+1 || p.f.image != recoveryTestImage {
		t.Fatalf("result=%v err=%v releases=%d image=%s", result, err, p.releases, p.f.image)
	}
	p.assertNoRisk(t)
}
