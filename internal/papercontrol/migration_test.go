package papercontrol

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

func TestDeploymentMigrationRequestAnyClockAndExplicitRepair(t *testing.T) {
	p := newDeploymentFixture(t)
	for _, tc := range []struct {
		hour, minute int
		request      string
		valid        bool
	}{{8, 14, "daily-test", true}, {8, 15, "daily-test", true}, {10, 30, "daily-test", true}, {13, 59, "daily-test", true}, {14, 0, "daily-test", true}, {10, 0, "daily-test/paused-repair-2026-10-01", true}, {10, 0, "daily-test/paused-validation-2026-10-01", true}, {10, 0, "daily-test/paused-repair-2026-09-30", false}, {10, 0, "daily-test/paused-night-repair-2026-09-24", true}, {10, 0, "daily-test/paused-night-repair-2026-09-23", false}, {10, 0, "daily-test/paused-night-repair-2026-10-02", false}, {10, 0, "../paused-repair-2026-10-01", false}} {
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
	if result["status"] != "portfolio_paper_configured" || result["paper_was_active"] != true || result["idempotent_replay"] != false || p.releases != 1 {
		t.Fatal(result, p.releases)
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
			if recoveryExists(p.d.pendingPath) {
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
	if err != nil || result["safe_paused"] != true || result["timers_enabled_active"] != false {
		t.Fatal(result, err)
	}
	p.assertNoRisk(t)
	p.failure = "terminal"
	_, err = p.d.Migrate(context.Background(), "daily-test/paused-validation-2026-10-01")
	if err == nil || !recoveryExists(p.d.gate) {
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
			if err == nil || result["original_restored"] != false || !recoveryExists(p.d.gate) || !recoveryExists(p.d.pendingPath) {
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

// A pending operation saved by a binary from before the 08:15 worker was
// renamed has no signal service in its unit snapshot; the new binary still
// recovers it through the official entry.
func TestDeploymentRecoversPendingSavedWithoutTheSignalUnit(t *testing.T) {
	p := newDeploymentFixture(t)
	// The old binary's Host has no signal service on disk.
	if err := os.Remove(filepath.Join(p.d.systemd, paperday.SignalUnit+".service")); err != nil {
		t.Fatal(err)
	}
	p.oldUnits, _ = p.d.unitFiles()
	p.crash = "timer"
	func() { defer func() { _ = recover() }(); _, _ = p.d.Migrate(context.Background(), "daily-test") }()
	raw, err := os.ReadFile(p.d.pendingPath)
	if err != nil {
		t.Fatal(err)
	}
	saved, err := recoveryJSON(raw)
	if err != nil {
		t.Fatal(err)
	}
	removed := 0
	for _, key := range []string{"unit_files", "installed_units"} {
		if units := recoveryMap(saved[key]); len(units) > 0 {
			if _, ok := units[paperday.SignalUnit+".service"]; ok {
				delete(units, paperday.SignalUnit+".service")
				removed++
			}
		}
	}
	if removed == 0 {
		t.Fatal("fixture pending has no unit snapshot")
	}
	if err = os.WriteFile(p.d.pendingPath, recoveryCanonical(saved), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err = p.d.Migrate(context.Background(), "daily-test"); err == nil || !recoveryExists(p.d.gate) {
		t.Fatal("interrupted operation replayed", err)
	}
	p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
	result, err := p.d.RecoverRelease(context.Background(), recoveryString(p.metadata, "image_digest"))
	if err != nil || result["original_restored"] != true || recoveryExists(p.d.pendingPath) {
		t.Fatal(result, err)
	}
}

// A pending operation saved by a binary from before the 07:45 review was
// retired carries the review timer state; the new binary still recovers it
// through the official entry instead of reporting a terminal mismatch.
func TestDeploymentRecoversPendingSavedWithRetiredReviewTimer(t *testing.T) {
	p := newDeploymentFixture(t)
	p.crash = "timer"
	func() { defer func() { _ = recover() }(); _, _ = p.d.Migrate(context.Background(), "daily-test") }()
	raw, err := os.ReadFile(p.d.pendingPath)
	if err != nil {
		t.Fatal(err)
	}
	saved, err := recoveryJSON(raw)
	if err != nil {
		t.Fatal(err)
	}
	saved["review_timer"] = recoveryObject{"UnitFileState": "enabled", "ActiveState": "active"}
	if err = os.WriteFile(p.d.pendingPath, recoveryCanonical(saved), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err = p.d.Migrate(context.Background(), "daily-test"); err == nil || !recoveryExists(p.d.gate) {
		t.Fatal("interrupted operation replayed", err)
	}
	p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
	result, err := p.d.RecoverRelease(context.Background(), recoveryString(p.metadata, "image_digest"))
	if err != nil || result["original_restored"] != true || recoveryExists(p.d.pendingPath) {
		t.Fatal(result, err)
	}
	p.assertNoRisk(t)
}
func TestDeploymentPendingMigrationRejectsDifferentTarget(t *testing.T) {
	p := newDeploymentFixture(t)
	p.crash = "timer"
	func() { defer func() { _ = recover() }(); _, _ = p.d.Migrate(context.Background(), "daily-test") }()
	_, err := p.d.Migrate(context.Background(), "daily-test/paused-validation-2026-10-01")
	if err == nil {
		t.Fatal("pending target changed")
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

// aiql-paper-tools only accepts the fixed <root>/paper alias. After the
// storage alias is canonicalized, the tools must still receive that alias
// for the very file the activation wrote.
func TestDeploymentActivationPassesToolsThePaperAlias(t *testing.T) {
	for _, alias := range []bool{false, true} {
		for _, request := range []string{"daily-test", "daily-test/paused-night-repair-2026-09-30"} {
			t.Run(fmt.Sprintf("alias=%t/%s", alias, request), func(t *testing.T) {
				p := newDeploymentFixture(t)
				root := p.d.cfg.Root
				if alias {
					target := filepath.Join(root, "operational")
					if err := os.Rename(p.d.paper, target); err != nil {
						t.Fatal(err)
					}
					if err := os.Symlink(target, p.d.paper); err != nil {
						t.Skipf("directory symlinks unavailable: %v", err)
					}
				}
				// A night repair outside the session replays no past decision.
				action, index, expected := "rehearse-selector", 2, 1
				if strings.Contains(request, "paused-night-repair") {
					p.paused()
					expected = 0
				}
				want := filepath.Join(root, "paper", "runtime", "agent-paper-control-context.pending.json")
				contextRaw, err := os.ReadFile(filepath.Join(p.d.dailyCandidates, "daily-test", "runtime-control", "contexts", "daily-test.json"))
				if err != nil {
					t.Fatal(err)
				}
				seen := 0
				previous := p.f.override
				p.f.override = func(c Command) (CommandResult, bool) {
					if c.Name == adapterTool && len(c.Args) > index && strings.HasPrefix(c.Args[0], "rehearse-") && c.Args[0] != "rehearse-night" {
						raw, readErr := os.ReadFile(c.Args[index])
						if c.Args[0] != action || c.Args[index] != want || readErr != nil || string(raw) != string(contextRaw) {
							t.Fatalf("%s received %q (read error %v)", c.Args[0], c.Args[index], readErr)
						}
						seen++
					}
					return previous(c)
				}
				result, err := p.d.Migrate(context.Background(), request)
				if err != nil || seen != expected {
					t.Fatal(result, err, seen)
				}
				if alias && p.d.runtime != filepath.Join(root, "operational", "runtime") {
					t.Fatal("storage alias was not canonicalized", p.d.runtime)
				}
				if recoveryExists(want) {
					t.Fatal("control context left behind")
				}
			})
		}
	}
}

func TestDeploymentActivationRefusesAControlContextAliasMismatch(t *testing.T) {
	// alias_other_file: both paths exist but name different files, so only
	// os.SameFile can refuse; that foreign file is never removed.
	for _, foreign := range []bool{false, true} {
		t.Run(map[bool]string{false: "alias_missing", true: "alias_other_file"}[foreign], func(t *testing.T) {
			p := newDeploymentFixture(t)
			// The canonical runtime directory no longer names the same file as the
			// fixed alias the tools receive. The original Context moves with it so the
			// refusal can still restore the original pair.
			p.d.runtime = filepath.Join(p.d.cfg.Root, "relocated", "runtime")
			original, err := os.ReadFile(p.f.r.contextPath)
			if err != nil {
				t.Fatal(err)
			}
			if err = repairWrite(filepath.Join(p.d.runtime, deploymentContexts[0]), original); err != nil {
				t.Fatal(err)
			}
			alias := filepath.Join(p.d.cfg.Root, "paper", "runtime", "agent-paper-control-context.pending.json")
			foreignRaw := []byte(`{"foreign":true}`)
			if foreign {
				if err = repairWrite(alias, foreignRaw); err != nil {
					t.Fatal(err)
				}
			}
			result, err := p.d.Migrate(context.Background(), "daily-test")
			var failure *Failure
			if !errors.As(err, &failure) || failure.Code != "paper_control_context_alias_invalid" || deploymentUnsafeError(err) || result["original_restored"] != true {
				t.Fatal(result, err)
			}
			for _, c := range p.f.calls {
				if c.Name == adapterTool || strings.Contains(strings.Join(c.Args, " "), "release create") {
					t.Fatal("activation continued past the alias mismatch", c.Args)
				}
			}
			if recoveryExists(filepath.Join(p.d.runtime, "agent-paper-control-context.pending.json")) {
				t.Fatal("control context left behind")
			}
			if raw, readErr := os.ReadFile(alias); foreign && (readErr != nil || string(raw) != string(foreignRaw)) || !foreign && recoveryExists(alias) {
				t.Fatal("alias path changed", foreign, readErr)
			}
			if restored, _ := os.ReadFile(filepath.Join(p.d.runtime, deploymentContexts[0])); string(restored) != string(original) {
				t.Fatal("original Context not restored")
			}
		})
	}
}
