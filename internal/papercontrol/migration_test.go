package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestDeploymentMigrationRequestWindowsAndExplicitRepair(t *testing.T) {
	p := newDeploymentFixture(t)
	for _, tc := range []struct {
		hour, minute int
		request      string
		valid        bool
	}{{8, 14, "daily-test", true}, {8, 15, "daily-test", false}, {13, 59, "daily-test", false}, {14, 0, "daily-test", true}, {10, 0, "daily-test/paused-repair-2026-10-01", true}, {10, 0, "daily-test/paused-validation-2026-10-01", true}, {10, 0, "daily-test/paused-repair-2026-09-30", false}, {10, 0, "daily-test/paused-night-repair-2026-09-24", true}, {10, 0, "daily-test/paused-night-repair-2026-09-23", false}, {10, 0, "daily-test/paused-night-repair-2026-10-02", false}, {10, 0, "../paused-repair-2026-10-01", false}} {
		p.f.now = time.Date(2026, 10, 1, tc.hour, tc.minute, 0, 0, p.f.now.Location())
		_, err := p.d.migrationRequest(tc.request)
		if (err == nil) != tc.valid {
			t.Fatalf("%s at %d:%d = %v", tc.request, tc.hour, tc.minute, err)
		}
	}
}
func TestDeploymentMigrationFromOldThreeTimersToOneAndIdempotentReplay(t *testing.T) {
	p := newDeploymentFixture(t)
	result, err := p.d.Migrate(context.Background(), "daily-test")
	if err != nil {
		t.Fatal(err)
	}
	if result["status"] != "portfolio_paper_configured" || result["paper_was_active"] != true || result["idempotent_replay"] != false || p.releases != 1 || p.f.review {
		t.Fatal(result, p.releases, p.f.review)
	}
	for name, active := range p.timers {
		if active != (name == "aiql-portfolio-paper-tick") {
			t.Fatal("timer " + name)
		}
	}
	result, err = p.d.Migrate(context.Background(), "daily-test")
	if err != nil || result["idempotent_replay"] != true || p.releases != 1 {
		t.Fatal(result, err, p.releases)
	}
	if recoveryExists(p.d.pendingPath) {
		t.Fatal("pending left")
	}
}
func TestDeploymentMigrationFailuresRestoreExactOldThreeAndReview(t *testing.T) {
	for _, failure := range []string{"release", "activate", "admit", "rehearse-selector", "timer"} {
		t.Run(failure, func(t *testing.T) {
			p := newDeploymentFixture(t)
			before, err := p.d.snapshot(context.Background(), true)
			if err != nil {
				t.Fatal(err)
			}
			p.failure = failure
			result, err := p.d.Migrate(context.Background(), "daily-test")
			if failure == "activate" || failure == "admit" {
				if !deploymentUnsafeError(err) || result["original_restored"] != false || !recoveryExists(p.d.gate) || !recoveryExists(p.d.pendingPath) {
					t.Fatal(result, err)
				}
				p.assertNoRisk(t)
				return
			}
			if err == nil || result["original_restored"] != true {
				t.Fatal(result, err)
			}
			after, err := p.d.snapshot(context.Background(), true)
			if err != nil || !recoveryEqual(before, after) {
				t.Fatalf("original pair/timers not restored %v\nbefore=%s\nafter=%s", err, recoveryCanonical(before), recoveryCanonical(after))
			}
			if !p.f.review || recoveryExists(p.d.pendingPath) {
				t.Fatal("review/pending not restored")
			}
			for _, name := range []string{"aiql-agent-paper-decision-premarket", "aiql-agent-paper-decision-intraday", "aiql-portfolio-paper-tick"} {
				if !p.timers[name] {
					t.Fatal("lost old timer " + name)
				}
			}
		})
	}
}
func TestDeploymentPausedValidationRequiresPausedBaselineAndVerifiesTerminal(t *testing.T) {
	p := newDeploymentFixture(t)
	_, err := p.d.Migrate(context.Background(), "daily-test/paused-validation-2026-10-01")
	if err == nil || p.releases != 0 || recoveryExists(p.d.pendingPath) {
		t.Fatal("active baseline accepted", err)
	}
	p.paused()
	result, err := p.d.Migrate(context.Background(), "daily-test/paused-validation-2026-10-01")
	if err != nil || result["safe_paused"] != true || result["timers_enabled_active"] != false || !p.f.review {
		t.Fatal(result, err)
	}
	p.assertNoRisk(t)
	p.failure = "terminal"
	_, err = p.d.Migrate(context.Background(), "daily-test/paused-validation-2026-10-01")
	if err == nil || !recoveryExists(p.d.gate) || p.f.review {
		t.Fatal("paused replay skipped terminal evidence", err)
	}
}
func TestDeploymentUnknownBrokerAndReleaseTimeoutNeverRollBackRisk(t *testing.T) {
	for _, failure := range []string{"broker", "timeout", "foreign_unit"} {
		t.Run(failure, func(t *testing.T) {
			p := newDeploymentFixture(t)
			old, _ := os.ReadFile(p.f.r.contextPath)
			switch failure {
			case "broker":
				p.positionAtPause()
			case "timeout":
				p.releaseTimeout = true
			case "foreign_unit":
				p.foreignUnit = true
			}
			result, err := p.d.Migrate(context.Background(), "daily-test")
			if err == nil || result["original_restored"] != false || !recoveryExists(p.d.gate) || !recoveryExists(p.d.pendingPath) || p.f.review {
				t.Fatal(result, err)
			}
			p.assertNoRisk(t)
			if failure == "broker" {
				current, _ := os.ReadFile(p.f.r.contextPath)
				if string(current) != string(old) || p.releases != 0 {
					t.Fatal("unknown Broker lost exit context")
				}
			}
			if failure == "foreign_unit" {
				raw, _ := os.ReadFile(filepath.Join(p.d.systemd, "aiql-portfolio-paper-tick.service"))
				if string(raw) != "foreign operator unit\n" || p.releases != 1 {
					t.Fatal("foreign definition overwritten")
				}
			}
		})
	}
}
func TestDeploymentMigrationInterruptionRequiresExplicitGenerationRecovery(t *testing.T) {
	for _, phase := range []string{"release", "activate", "timer"} {
		t.Run(phase, func(t *testing.T) {
			p := newDeploymentFixture(t)
			p.crash = phase
			func() {
				defer func() {
					if recover() == nil {
						t.Fatal("expected crash")
					}
				}()
				_, _ = p.d.Migrate(context.Background(), "daily-test")
			}()
			if !recoveryExists(p.d.pendingPath) {
				t.Fatal("missing recovery marker")
			}
			result, err := p.d.Migrate(context.Background(), "daily-test")
			if err == nil || !recoveryExists(p.d.gate) || !recoveryExists(p.d.pendingPath) {
				t.Fatal("interrupted operation replayed", result, err)
			}
			p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
			result, err = p.d.RecoverRelease(context.Background(), recoveryString(p.metadata, "image_digest"))
			if err != nil || result["original_restored"] != true || result["resume_required"] != true || recoveryExists(p.d.pendingPath) {
				t.Fatal(result, err)
			}
			p.assertNoRisk(t)
		})
	}
}
func TestDeploymentPendingMigrationRejectsDifferentTargetAndEarlyReview(t *testing.T) {
	p := newDeploymentFixture(t)
	p.crash = "timer"
	func() { defer func() { _ = recover() }(); _, _ = p.d.Migrate(context.Background(), "daily-test") }()
	_, err := p.d.Migrate(context.Background(), "daily-test/paused-validation-2026-10-01")
	if err == nil {
		t.Fatal("pending target changed")
	}
	p.f.review = true
	_, err = p.d.Migrate(context.Background(), "daily-test")
	if err == nil || !recoveryExists(p.d.gate) {
		t.Fatal("early review enabled accepted", err)
	}
}
func TestDeploymentHistoricalNightRehearsalFailureCannotEnableTimer(t *testing.T) {
	p := newDeploymentFixture(t)
	p.paused()
	p.failure = "rehearse-night"
	result, err := p.d.Migrate(context.Background(), "daily-test/paused-night-repair-2026-09-30")
	if err == nil || result["original_restored"] != true {
		t.Fatal(result, err)
	}
	p.assertNoRisk(t)
	for _, c := range p.f.calls {
		if c.Name == "systemctl" && c.Args[0] == "enable" && strings.Contains(strings.Join(c.Args, " "), "portfolio-paper-tick") {
			t.Fatal("night rehearsal failure enabled tick")
		}
	}
}
func TestDeploymentInvalidSelectorRejectedBeforeAnyPause(t *testing.T) {
	p := newDeploymentFixture(t)
	_ = os.WriteFile(filepath.Join(p.d.dailyCandidates, "daily-test/selector.json"), []byte(`{"version":"foreign"}`), 0600)
	_, err := p.d.Migrate(context.Background(), "daily-test")
	if err == nil || p.releases != 0 || recoveryExists(p.d.pendingPath) {
		t.Fatal(err)
	}
	for _, c := range p.f.calls {
		if c.Name == "systemctl" && c.Args[0] == "disable" {
			t.Fatal("paused before candidate verification")
		}
	}
}

func TestDeploymentUnknownAdmissionAndContextTerminalNeverRollsBackOrReplays(t *testing.T) {
	for _, stage := range []string{"release create", "activate-experimental-paper", "paper-day activate", "paper-portfolio reconcile"} {
		t.Run(stage, func(t *testing.T) {
			p := newDeploymentFixture(t)
			base := p.d.cfg.Runner
			lost := false
			p.d.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
				result, err := base.Run(ctx, c)
				if err == nil && !lost && strings.Contains(strings.Join(c.Args, " "), stage) {
					lost = true
					return result, context.DeadlineExceeded
				}
				return result, err
			})
			result, err := p.d.Migrate(context.Background(), "daily-test")
			if err == nil || !deploymentUnsafeError(err) || result["original_restored"] != false || !lost || p.releases != 1 || !recoveryExists(p.d.gate) || !recoveryExists(p.d.pendingPath) {
				t.Fatalf("unknown %s rolled back: %v %v releases=%d", stage, result, err, p.releases)
			}
			p.assertNoRisk(t)
			calls := len(p.f.calls)
			_, retryErr := p.d.Migrate(context.Background(), "daily-test")
			if retryErr == nil || p.releases != 1 {
				t.Fatal("unknown result was blindly replayed", retryErr)
			}
			for _, call := range p.f.calls[calls:] {
				if call.Name == "docker" && len(call.Args) > 0 && call.Args[0] == "exec" {
					t.Fatal("unknown Runtime mutation replayed", call.Args)
				}
			}
		})
	}
}
