package papercontrol

import (
	"context"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// reviewEnableFixture is an active, healthy Portfolio Paper Host whose
// independent review timer is still off, as after a Migrate or an active
// paired Upgrade.
type reviewEnableFixture struct {
	f                                    *recoveryFixture
	c                                    *Controller
	status                               recoveryObject
	health, live, reviewLoad             string
	enablePartial, enableNoop, noUnpause bool
}

func newReviewEnableFixture(t *testing.T) *reviewEnableFixture {
	t.Helper()
	f := newRecoveryFixture(t)
	f.active, f.review = true, false
	p := &reviewEnableFixture{f: f, health: "running|healthy|" + f.image, live: "exited"}
	p.writeProgram(recoveryObject{"operational_release_id": "fixture-release", "exact_image_digest": f.image, "task_id": "fixture-portfolio"})
	f.override = func(c Command) (CommandResult, bool) {
		text := strings.Join(append([]string{c.Name}, c.Args...), " ")
		switch {
		case strings.Contains(text, "paper-portfolio status"):
			return recoveryTestObject(p.status), true
		case c.Name == "docker" && len(c.Args) > 0 && c.Args[0] == "inspect" && c.Args[len(c.Args)-1] == "aiql-live":
			return CommandResult{Stdout: []byte(p.live)}, true
		case c.Name == "docker" && len(c.Args) > 0 && c.Args[0] == "inspect":
			return CommandResult{Stdout: []byte(p.health)}, true
		case c.Name == "systemctl" && len(c.Args) == 3 && c.Args[0] == "show" && c.Args[1] == repairReview && p.reviewLoad != "":
			return CommandResult{Stdout: []byte("Id=" + repairReview + "\nLoadState=" + p.reviewLoad + "\nUnitFileState=disabled\nActiveState=inactive\nJob=0")}, true
		case c.Name == "systemctl" && len(c.Args) == 3 && c.Args[0] == "enable" && c.Args[2] == repairReview && p.enablePartial:
			f.review = true
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, true
		case c.Name == "systemctl" && len(c.Args) == 3 && c.Args[0] == "enable" && c.Args[2] == repairReview && p.enableNoop:
			return CommandResult{}, true
		case c.Name == "systemctl" && len(c.Args) == 3 && c.Args[0] == "disable" && c.Args[2] == repairReview && p.noUnpause:
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, true
		}
		return CommandResult{}, false
	}
	var err error
	p.c, err = NewController(f.r.cfg)
	if err != nil {
		t.Fatal(err)
	}
	return p
}

// writeProgram publishes the active Program and binds the Runtime status to
// its exact bytes, as the real paper-portfolio status reports them.
func (p *reviewEnableFixture) writeProgram(program recoveryObject) {
	raw := recoveryCanonical(program)
	p.f.write("paper/workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json", raw)
	p.status = recoveryObject{"status": "observed", "release_id": "fixture-release", "program_sha256": recoveryHash(raw), "pending_order": false, "day_lane_flat": true, "multi_day_held": false, "simulation": true, "live_effect": "none"}
}

func (p *reviewEnableFixture) enable(release string) (DeploymentResult, error) {
	value, err := p.c.Execute(context.Background(), []string{"review-enable", release})
	result, _ := value.(DeploymentResult)
	return result, err
}

// assertReadOnlyTrading proves review-enable never touched a trading timer,
// never reached the Broker and never ran a Runtime mutation.
func (p *reviewEnableFixture) assertReadOnlyTrading(t *testing.T) {
	t.Helper()
	for _, c := range p.f.calls {
		text := strings.Join(append([]string{c.Name}, c.Args...), " ")
		if c.Name == "systemctl" && len(c.Args) > 0 && (c.Args[0] == "enable" || c.Args[0] == "disable" || c.Args[0] == "start" || c.Args[0] == "stop" || c.Args[0] == "restart") {
			if len(c.Args) != 3 || c.Args[1] != "--now" || c.Args[2] != repairReview {
				t.Fatalf("review-enable mutated a non-review unit: %s", text)
			}
		}
		if c.Name == "docker" && len(c.Args) > 0 && c.Args[0] == "exec" && !strings.Contains(text, "paper-portfolio status") && !strings.Contains(text, " test -S ") {
			t.Fatalf("review-enable ran a Runtime command beyond the read-only status: %s", text)
		}
		if c.Name == "docker" && len(c.Args) > 0 && c.Args[0] != "exec" && c.Args[0] != "inspect" {
			t.Fatalf("review-enable changed a container: %s", text)
		}
	}
	if !p.f.active {
		t.Fatal("review-enable changed the Portfolio timer set")
	}
}

func TestReviewEnableTurnsOnOnlyTheReviewTimerForTheExactActiveRelease(t *testing.T) {
	p := newReviewEnableFixture(t)
	control := filepath.Join(p.f.r.host, "control.lock")
	p.f.before = func(c Command) {
		if c.Name == "systemctl" && len(c.Args) > 0 && (c.Args[0] == "enable" || c.Args[0] == "disable") && !p.f.locks.Owned(control) {
			t.Fatal("review timer changed without the Host control lock")
		}
	}
	result, err := p.enable("fixture-release")
	if err != nil {
		t.Fatal(err)
	}
	if !p.f.review || result["status"] != "review_timer_enabled" || result["release_id"] != "fixture-release" || result["image_digest"] != p.f.image || result["program_sha256"] != p.status["program_sha256"] || result["enabled"] != true || result["active"] != true || result["idempotent_replay"] != false || result["trading_timers_changed"] != false || result["transaction_authority"] != false || result["live_effect"] != "none" {
		t.Fatal(result, p.f.review)
	}
	enables := 0
	for _, c := range p.f.calls {
		if c.Name == "systemctl" && len(c.Args) == 3 && c.Args[0] == "enable" && c.Args[2] == repairReview {
			enables++
		}
	}
	if enables != 1 {
		t.Fatalf("review timer enabled %d times", enables)
	}
	p.assertReadOnlyTrading(t)
	if p.f.locks.Owned(control) {
		t.Fatal("control lock leaked")
	}
}

func TestReviewEnableReplayOnEnabledTimerChangesNothing(t *testing.T) {
	p := newReviewEnableFixture(t)
	p.f.review = true
	result, err := p.enable("fixture-release")
	if err != nil || result["status"] != "review_timer_enabled" || result["idempotent_replay"] != true || !p.f.review {
		t.Fatal(result, err)
	}
	p.f.assertNoToggle()
	p.assertReadOnlyTrading(t)
}

func TestReviewEnableRefusesUnlessEveryPreconditionHolds(t *testing.T) {
	otherImage := strings.Replace(recoveryTestImage, strings.Repeat("a", 64), strings.Repeat("c", 64), 1)
	for _, tc := range []struct {
		name, release, code string
		mutate              func(*reviewEnableFixture)
	}{
		{"release_mismatch", "other-release", "paper_review_release_mismatch", func(*reviewEnableFixture) {}},
		{"recovery_gate", "fixture-release", "paper_recovery_required", func(p *reviewEnableFixture) {
			p.f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("safety pause"))
		}},
		{"switch_pending", "fixture-release", "paper_other_operation_pending", func(p *reviewEnableFixture) {
			p.f.write("host/paper-switch.pending.json", []byte("{}"))
		}},
		{"repair_pending", "fixture-release", "paper_other_operation_pending", func(p *reviewEnableFixture) {
			p.f.write("host/portfolio-repair.pending.json", []byte("{}"))
		}},
		{"install_pending", "fixture-release", "paper_other_operation_pending", func(p *reviewEnableFixture) {
			p.f.write("host/host-control-install.pending.json", []byte("{}"))
		}},
		{"runtime_command_unknown", "fixture-release", "runtime_command_terminal_unknown", func(p *reviewEnableFixture) {
			p.f.write("host/runtime-command.pending.json", []byte("{}"))
		}},
		{"paper_paused", "fixture-release", "paper_review_requires_active_paper", func(p *reviewEnableFixture) { p.f.active = false }},
		{"trial_timers_mixed", "fixture-release", "paper_review_requires_active_paper", func(p *reviewEnableFixture) { p.f.trial = true }},
		{"unhealthy", "fixture-release", "paper_not_healthy_exact_image", func(p *reviewEnableFixture) {
			p.health = "running|unhealthy|" + p.f.image
		}},
		{"container_image_mismatch", "fixture-release", "paper_not_healthy_exact_image", func(p *reviewEnableFixture) {
			p.health = "running|healthy|" + otherImage
		}},
		{"live_running", "fixture-release", "live_not_stopped", func(p *reviewEnableFixture) { p.live = "running" }},
		{"live_unknown", "fixture-release", "live_not_stopped", func(p *reviewEnableFixture) { p.live = "" }},
		{"pending_order", "fixture-release", "paper_review_pending_order", func(p *reviewEnableFixture) { p.status["pending_order"] = true }},
		{"pending_order_unknown", "fixture-release", "paper_review_pending_order", func(p *reviewEnableFixture) { delete(p.status, "pending_order") }},
		{"program_hash_mismatch", "fixture-release", "paper_review_program_mismatch", func(p *reviewEnableFixture) {
			p.status["program_sha256"] = strings.Repeat("c", 64)
		}},
		{"program_release_mismatch", "fixture-release", "paper_review_program_mismatch", func(p *reviewEnableFixture) {
			p.writeProgram(recoveryObject{"operational_release_id": "other-release", "exact_image_digest": p.f.image})
		}},
		{"program_image_mismatch", "fixture-release", "paper_review_program_mismatch", func(p *reviewEnableFixture) {
			p.writeProgram(recoveryObject{"operational_release_id": "fixture-release", "exact_image_digest": otherImage})
		}},
		{"status_release_mismatch", "fixture-release", "portfolio_program_invalid", func(p *reviewEnableFixture) { p.status["release_id"] = "other-release" }},
		{"status_not_simulation", "fixture-release", "portfolio_program_invalid", func(p *reviewEnableFixture) { p.status["simulation"] = false }},
		{"status_live_effect", "fixture-release", "portfolio_program_invalid", func(p *reviewEnableFixture) { p.status["live_effect"] = "order" }},
		{"context_expired", "fixture-release", "portfolio_context_expired", func(p *reviewEnableFixture) {
			p.f.write("paper/runtime/agent-paper-runtime-context.json", recoveryCanonical(recoveryObject{"daily_context_schema_version": 1, "mode": "paper", "status": "active", "operational_release_id": "fixture-release", "exact_image_digest": p.f.image, "not_before": p.f.now.Add(-48 * time.Hour).Format(time.RFC3339), "expires_at": p.f.now.Add(-time.Hour).Format(time.RFC3339)}))
		}},
		{"review_timer_not_installed", "fixture-release", "paper_review_timer_unavailable", func(p *reviewEnableFixture) { p.reviewLoad = "not-found" }},
		{"gate_appears_during_checks", "fixture-release", "paper_recovery_required", func(p *reviewEnableFixture) {
			p.f.before = func(c Command) {
				if strings.Contains(strings.Join(c.Args, " "), "paper-portfolio status") {
					p.f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("safety pause"))
				}
			}
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			p := newReviewEnableFixture(t)
			tc.mutate(p)
			active := p.f.active
			_, err := p.enable(tc.release)
			if err == nil || deploymentCode(err) != tc.code {
				t.Fatalf("error %v, want %s", err, tc.code)
			}
			if p.f.review {
				t.Fatal("review timer enabled despite a failed precondition")
			}
			p.f.assertNoToggle()
			if p.f.active != active {
				t.Fatal("refusal changed the Portfolio timer set")
			}
			if PublicError(err, nil).Code != tc.code {
				t.Fatal("public code differs", PublicError(err, nil).Code)
			}
		})
	}
}

func TestReviewEnableArgumentsAreFixedAndCheckedBeforeAnyHostCall(t *testing.T) {
	for _, args := range [][]string{{"review-enable"}, {"review-enable", "fixture-release", "extra"}} {
		p := newReviewEnableFixture(t)
		_, err := p.c.Execute(context.Background(), args)
		if deploymentCode(err) != "control_arguments_invalid" || len(p.f.calls) != 0 {
			t.Fatal(args, err, len(p.f.calls))
		}
	}
	for _, release := range []string{"", ".", "..", "../fixture-release", "fixture/release", "-fixture", strings.Repeat("a", 129), "fixture release"} {
		p := newReviewEnableFixture(t)
		_, err := p.enable(release)
		if deploymentCode(err) != "paper_review_enable_request_invalid" || len(p.f.calls) != 0 || p.f.review {
			t.Fatalf("release %q accepted: %v calls=%d", release, err, len(p.f.calls))
		}
	}
}

func TestReviewEnableFailureRollsBackToDisabledAndReportsRecoveryFacts(t *testing.T) {
	for _, tc := range []struct {
		name                     string
		partial, noop, noUnpause bool
		rolledBack               bool
	}{
		{name: "enable_exit_partial", partial: true, rolledBack: true},
		{name: "enable_unverified", noop: true, rolledBack: true},
		{name: "rollback_failed", partial: true, noUnpause: true, rolledBack: false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			p := newReviewEnableFixture(t)
			p.enablePartial, p.enableNoop, p.noUnpause = tc.partial, tc.noop, tc.noUnpause
			result, err := p.enable("fixture-release")
			if deploymentCode(err) != "paper_review_enable_failed" || result["status"] != "review_enable_failed" || result["enabled"] != false {
				t.Fatal(result, err)
			}
			public := PublicError(err, result)
			if public.Details["rollback_completed"] != tc.rolledBack || public.Details["recovery_required"] != !tc.rolledBack {
				t.Fatal(public.Details)
			}
			if tc.rolledBack && p.f.review {
				t.Fatal("failed enable left the review timer on")
			}
			if !tc.rolledBack && !p.f.review {
				t.Fatal("fixture did not leave the partial review state")
			}
			if recoveryExists(p.f.r.gate) {
				t.Fatal("a review-only failure must not block trading with the Recovery Gate")
			}
			p.assertReadOnlyTrading(t)
		})
	}
}
