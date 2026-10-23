package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// upgradeWeekendFixture is the first takeover slot: Saturday after the Friday
// night session, with the accepted input of the last completed trading date.
func upgradeWeekendFixture(t *testing.T, night string) (*deploymentFixture, *installFixture, []byte, *[]string) {
	t.Helper()
	saturday := time.Date(2026, 10, 24, 14, 30, 0, 0, time.FixedZone("Asia/Taipei", 8*3600))
	p, host, raw := newUpgradeFixtureAt(t, saturday, night)
	order := &[]string{}
	base := p.f.override
	p.f.override = func(c Command) (CommandResult, bool) {
		if c.Name == adapterTool && len(c.Args) > 0 {
			*order = append(*order, c.Args[0])
			switch c.Args[0] {
			case "rehearse-selector":
				// A new input capture on a non-trading date fails closed exactly
				// as internal/agentpaperexecution/input_snapshot.go does.
				return CommandResult{ExitCode: 1, Stderr: []byte("input capture calendar: official trading date required")}, true
			case "rehearse-offsession":
				// aiql-paper-tools anchors the isolated replay to the requested date.
				v := recoveryObject{"status": "passed", "execution_scope": "isolated_selection_and_acceptance", "trading_date": c.Args[3], "replay_anchor": c.Args[3], "replay_age_days": 0, "selector_version": "2.0.0", "regime_binding_version": "2.1.0", "decision_action": "cash", "strategy_eligibility_verified": true, "historical_regime_binding_verified": true, "canonical_shadow_reused": false, "proposal_sha256": strings.Repeat("b", 64), "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
				return recoveryTestObject(v), true
			case "rehearse-night":
				// 2026-10-26 is a TAIFEX holiday, so the Friday night belongs to Tuesday.
				return recoveryTestObject(recoveryObject{"status": "night_input_rehearsal_passed", "image_digest": p.f.image, "signal_date": c.Args[1], "trading_date": "2026-10-27", "strategy_id": "tmf-day-price-shock-night-reversal", "strategy_version": "0.2.0", "signal": "flat", "evidence_mode": "historical-rehearsal", "regime_direction": "Sideway", "orders_submitted": 0, "canonical_decision_changed": false, "simulation": true, "live_effect": "none"}), true
			}
		}
		return base(c)
	}
	return p, host, raw, order
}
func upgradeEvidence(p *deploymentFixture, stage string) []Event {
	found := []Event{}
	for _, event := range p.f.events {
		if event.Stage == stage {
			found = append(found, event)
		}
	}
	return found
}
func upgradeCallIndex(p *deploymentFixture, match func(Command) bool) int {
	for index, c := range p.f.calls {
		if match(c) {
			return index
		}
	}
	return -1
}
func upgradeOldTimersExact(t *testing.T, p *deploymentFixture) {
	t.Helper()
	for name, active := range p.timers {
		want := recoveryHas([]string{"aiql-agent-paper-decision-premarket", "aiql-agent-paper-decision-intraday", "aiql-portfolio-paper-tick"}, name)
		if active != want {
			t.Fatal("original timer set not restored exactly", name, active)
		}
	}
}

// An off-session receipt anchored to another day than the accepted input's
// date is not this Upgrade's evidence: the activation refuses it.
func TestPairedUpgradeWeekendRefusesAReplayAnchoredToAnotherDay(t *testing.T) {
	p, host, raw, _ := upgradeWeekendFixture(t, "2026-10-23")
	base := p.f.override
	p.f.override = func(c Command) (CommandResult, bool) {
		if c.Name == adapterTool && len(c.Args) > 0 && c.Args[0] == "rehearse-offsession" {
			v := recoveryObject{"status": "passed", "execution_scope": "isolated_selection_and_acceptance", "trading_date": "2026-10-22", "replay_anchor": "2026-10-22", "replay_age_days": 0, "selector_version": "2.0.0", "regime_binding_version": "2.1.0", "decision_action": "cash", "strategy_eligibility_verified": true, "historical_regime_binding_verified": true, "canonical_shadow_reused": false, "proposal_sha256": strings.Repeat("b", 64), "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
			return recoveryTestObject(v), true
		}
		return base(c)
	}
	if _, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw); err == nil || PublicError(err, nil).Code != "paper_offsession_rehearsal_invalid" {
		t.Fatalf("foreign anchor accepted: %v", err)
	}
	if len(upgradeEvidence(p, "offsession_selector_replay")) != 0 || len(upgradeEvidence(p, "night_input_rehearsal")) != 0 {
		t.Fatal("foreign replay recorded as evidence")
	}
}

func TestPairedUpgradeWeekendReplaysAcceptedInputAndResumesOnlyAfterNightRehearsal(t *testing.T) {
	p, host, raw, order := upgradeWeekendFixture(t, "2026-10-23")
	result, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
	if err != nil || result["status"] != "paper_upgrade_applied" || result["paper_was_active"] != true || result["timers_enabled_active"] != true || !recoveryEqual(result["target"], upgradeDerivedTarget(p)) {
		t.Fatal(result, err)
	}
	if strings.Join(*order, ",") != "rehearse-offsession,rehearse-night" {
		t.Fatal("weekend Upgrade must replay accepted input, never capture a new trading day", *order)
	}
	offsession := upgradeEvidence(p, "offsession_selector_replay")
	night := upgradeEvidence(p, "night_input_rehearsal")
	if len(offsession) != 1 || offsession[0].Details["status"] != "offsession_selector_replay_recorded" || offsession[0].Details["replay_anchor"] != "2026-10-23" || offsession[0].Details["orders_submitted"] != 0 || offsession[0].Details["broker_access"] != false || offsession[0].Details["live_effect"] != "none" {
		t.Fatal("missing off-session replay evidence", offsession)
	}
	if len(night) != 1 || night[0].Details["signal_date"] != "2026-10-23" || night[0].Details["image_digest"] != p.metadata["image_digest"] || night[0].Details["live_effect"] != "none" {
		t.Fatal("missing night input rehearsal evidence", night)
	}
	if len(upgradeEvidence(p, "active_selector_rehearsal")) != 0 {
		t.Fatal("weekend Upgrade recorded a trading-day selector rehearsal")
	}
	enabled := upgradeCallIndex(p, func(c Command) bool {
		return c.Name == "systemctl" && len(c.Args) > 0 && c.Args[0] == "enable" && recoveryHas(c.Args, "aiql-portfolio-paper-tick.timer")
	})
	rehearsed := upgradeCallIndex(p, func(c Command) bool { return c.Name == adapterTool && c.Args[0] == "rehearse-night" })
	if enabled < 0 || rehearsed < 0 || enabled < rehearsed {
		t.Fatal("target timers resumed before the night input rehearsal", enabled, rehearsed)
	}
	for name, active := range p.timers {
		if active != (name == "aiql-portfolio-paper-tick") {
			t.Fatal(name, active)
		}
	}
	if recoveryExists(p.d.pendingPath) || recoveryExists(p.d.gate) {
		t.Fatal("applied Upgrade left an operation behind")
	}
}
func TestPairedUpgradeWeekendExpiryAtFinalCheckRestoresOriginalWithoutResume(t *testing.T) {
	p, host, raw, _ := upgradeWeekendFixture(t, "2026-10-23")
	body, _ := recoveryJSON(raw)
	expires, err := time.Parse(time.RFC3339Nano, recoveryString(body, "expires_at"))
	if err != nil {
		t.Fatal(err)
	}
	installer, _ := NewInstaller(p.d.cfg)
	binary, _ := installer.target("/usr/local/bin/aiql-agent-paper")
	original, _ := os.ReadFile(binary)
	// Every earlier deadline check passes; the lease ends during the last
	// zero-order rehearsal, so only the check before resume can stop it.
	base := p.f.override
	enabledTarget := false
	p.f.override = func(c Command) (CommandResult, bool) {
		if c.Name == adapterTool && len(c.Args) > 0 && c.Args[0] == "rehearse-night" {
			p.f.now = expires
		}
		if c.Name == "systemctl" && len(c.Args) > 0 && c.Args[0] == "enable" && strings.TrimSpace(p.f.image) != recoveryTestImage {
			enabledTarget = true
		}
		return base(c)
	}
	result, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
	recoveryWantCode(t, err, "paper_upgrade_request_expired")
	if result["status"] != "paper_upgrade_failed" || result["original_restored"] != true || result["recovery_required"] != false {
		t.Fatal(result)
	}
	if len(upgradeEvidence(p, "offsession_selector_replay")) != 1 || len(upgradeEvidence(p, "night_input_rehearsal")) != 1 {
		t.Fatal("rehearsals before the final check were not observed")
	}
	if enabledTarget {
		t.Fatal("expired lease enabled a timer on the target image")
	}
	if after, _ := os.ReadFile(binary); string(after) != string(original) {
		t.Fatal("old Host not restored")
	}
	if strings.TrimSpace(p.f.image) != recoveryTestImage {
		t.Fatal("old image not restored", p.f.image)
	}
	upgradeOldTimersExact(t, p)
	if recoveryExists(p.d.pendingPath) || recoveryExists(p.d.gate) || recoveryExists(filepath.Join(p.d.cfg.StateDir, "host-control-install.pending.json")) {
		t.Fatal("known failure left an operation behind")
	}
}
func TestPairedUpgradeWeekendWithoutNightInputFailsClosedAndRestores(t *testing.T) {
	p, host, raw, order := upgradeWeekendFixture(t, "")
	result, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
	recoveryWantCode(t, err, "paper_selector_rehearsal_failed")
	if result["status"] != "paper_upgrade_failed" || result["original_restored"] != true || strings.Join(*order, ",") != "rehearse-selector" {
		t.Fatal(result, *order)
	}
	upgradeOldTimersExact(t, p)
}
