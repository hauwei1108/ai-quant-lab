package papercontrol

import (
	"context"
	"encoding/base64"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func newUpgradeFixture(t *testing.T) (*deploymentFixture, *installFixture, []byte) {
	return newUpgradeFixtureAt(t, time.Time{}, "")
}
func newUpgradeFixtureAt(t *testing.T, now time.Time, night string) (*deploymentFixture, *installFixture, []byte) {
	return newUpgradeFixtureScope(t, now, night, false)
}

// newUpgradeFixtureAt rebuilds the time-bound Contexts around now when a
// clock is given, so a weekend or holiday Upgrade runs against valid bindings.
// changedScope gives the target a new day plan, strategy version and entry
// authority, as a Release that changes its bindings does.
func newUpgradeFixtureScope(t *testing.T, now time.Time, night string, changedScope bool) (*deploymentFixture, *installFixture, []byte) {
	p := newDeploymentFixture(t)
	if !now.IsZero() {
		p.f.now = now
		current, err := repairObject(p.f.r.contextPath)
		if err != nil {
			t.Fatal(err)
		}
		current["not_before"], current["expires_at"] = now.Add(-24*time.Hour).Format(time.RFC3339), now.Add(72*time.Hour).Format(time.RFC3339)
		p.f.write("paper/runtime/agent-paper-runtime-context.json", recoveryCanonical(current))
		p.prepareDaily()
	}
	upgradeScopeFixture(t, p, changedScope)
	p.f.bundleInstall = true
	host := newInstallFixture(t)
	root := p.f.r.cfg.Root
	p.d.systemd = filepath.Join(root, "etc/systemd/system")
	p.d.cfg.Configuration["install_root"] = root
	p.d.cfg.Configuration["systemd_dir"] = p.d.systemd
	for name, value := range p.oldUnits {
		raw, _ := base64.StdEncoding.DecodeString(recoveryString(recoveryMap(value), "content_base64"))
		mode, _ := recoveryInt(recoveryMap(value)["mode"])
		if err := installAtomic(filepath.Join(p.d.systemd, name), raw, os.FileMode(mode)); err != nil {
			t.Fatal(err)
		}
	}
	installed, _ := NewInstaller(p.d.cfg)
	for target := range installed.allowedTargets() {
		if strings.HasPrefix(target, "/etc/systemd/system/") {
			continue
		}
		path, _ := installed.target(target)
		host.write(path, []byte("original-host-file\n"))
	}
	// The upgrade's image release is the Go-native apply; the fixture keeps the
	// pointer and the failure injection and leaves the unit files alone.
	fixtureApply := applyPaper
	applyPaper = func(d *Deployment, ctx context.Context, image string, configurationOnly bool) error {
		if configurationOnly {
			return fixtureApply(d, ctx, image, true)
		}
		p.releases++
		p.f.image = image
		p.f.write("deployments/paper.current", []byte(p.f.image))
		if _, ok := p.hit("release"); ok {
			return fail("paper_release_failed")
		}
		return nil
	}
	t.Cleanup(func() { applyPaper = fixtureApply })
	// All effects run against private files; only fixed command contracts are faked.
	p.f.override = func(c Command) (CommandResult, bool) {
		if c.Name == "docker" && len(c.Args) > 2 && c.Args[0] == "inspect" && c.Args[2] == "{{.Image}}" {
			return CommandResult{Stdout: []byte(p.f.image)}, true
		}
		if c.Name == "docker" && len(c.Args) > 2 && c.Args[0] == "inspect" && c.Args[2] == "{{.Id}}|{{.State.Running}}" {
			return CommandResult{Stdout: []byte(fmt.Sprintf("%064x|true", p.releases+1))}, true
		}
		if c.Name == "docker" && len(c.Args) > 0 && c.Args[0] == "ps" {
			return CommandResult{}, true
		}
		if c.Name == filepath.Join(host.bundle, "aiql-agent-paper") || c.Name == "bash" || c.Name == "python3" {
			out, err := host.run(context.Background(), c)
			if err != nil {
				t.Fatal(err)
			}
			return out, true
		}
		if c.Name == "systemctl" {
			if c.Args[0] == "daemon-reload" {
				if out, ok := p.hit("hostreload"); ok {
					return out, true
				}
				return CommandResult{}, true
			}
			if len(c.Args) == 2 && recoveryHas([]string{"enable", "disable", "start", "stop"}, c.Args[0]) {
				name := c.Args[1]
				state := host.states[name]
				if state == nil {
					state = map[string]string{"UnitFileState": "disabled", "ActiveState": "inactive"}
					host.states[name] = state
				}
				switch c.Args[0] {
				case "enable":
					state["UnitFileState"] = "enabled"
				case "disable":
					state["UnitFileState"] = "disabled"
				case "start":
					state["ActiveState"] = "active"
				case "stop":
					state["ActiveState"] = "inactive"
				}
				return CommandResult{}, true
			}
			if c.Args[0] == "show" {
				out, ok := p.run(c)
				if !ok {
					return out, false
				}
				blocks := strings.Split(string(out.Stdout), "\n\n")
				for index, block := range blocks {
					lines := strings.Split(block, "\n")
					name := strings.TrimPrefix(lines[0], "Id=")
					if state, exists := host.states[name]; exists {
						for n, line := range lines {
							if strings.HasPrefix(line, "ActiveState=") {
								lines[n] = "ActiveState=" + state["ActiveState"]
							}
							if strings.HasPrefix(line, "UnitFileState=") {
								lines[n] = "UnitFileState=" + state["UnitFileState"]
							}
						}
						blocks[index] = strings.Join(lines, "\n")
					}
				}
				out.Stdout = []byte(strings.Join(blocks, "\n\n"))
				return out, true
			}
		}
		return p.run(c)
	}
	binding, _, err := p.d.recovery.bindings(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	expected := recoveryObject{}
	for _, key := range repairBindingKeys {
		expected[key] = binding[key]
	}
	// The request names only the prepared Release and image; Upgrade derives
	// Context and Program from the SHA-verified prepared.json.
	target := recoveryObject{"release_id": p.metadata["release_id"], "image_digest": p.metadata["image_digest"]}
	raw := recoveryCanonical(recoveryObject{"paper_upgrade_schema_version": 1, "expected_before": expected, "target": target, "host_bundle_sha256": strings.Repeat("c", 64), "issued_at": p.f.now.Format(time.RFC3339), "expires_at": p.f.now.Add(25 * time.Minute).Format(time.RFC3339), "night_input_date": night})
	return p, host, raw
}
func upgradeDerivedTarget(p *deploymentFixture) recoveryObject {
	return recoveryObject{"release_id": p.metadata["release_id"], "image_digest": p.metadata["image_digest"], "context_sha256": recoveryMap(p.metadata["context_reference"])["sha256"], "program_sha256": recoveryMap(p.metadata["portfolio_program_reference"])["sha256"]}
}
func upgradeScopeFixture(t *testing.T, p *deploymentFixture, changed bool) {
	t.Helper()
	refs := []any{}
	publish := func(relative string, value any, candidate bool) recoveryObject {
		raw := recoveryCanonical(value)
		path := "workspace/automation/runtime-control/" + relative
		target := filepath.Join(p.d.paper, filepath.FromSlash(path))
		ref := recoveryObject{"path": path, "sha256": recoveryHash(raw)}
		if candidate {
			target = filepath.Join(p.d.dailyCandidates, "daily-test/runtime-control", filepath.FromSlash(relative))
			refs = append(refs, ref)
		}
		if err := repairWrite(target, raw); err != nil {
			t.Fatal(err)
		}
		return ref
	}
	roster := recoveryObject{"strategies": []any{recoveryObject{"strategy_id": "fixed", "version": "1.0.0"}}}
	oldRoster := publish("rosters/fixture-release.json", roster, false)
	newRoster := publish("rosters/daily-test.json", roster, true)
	oldContext, err := repairObject(p.f.r.contextPath)
	if err != nil {
		t.Fatal(err)
	}
	oldContext["roster_reference"] = oldRoster
	p.f.write("paper/runtime/agent-paper-runtime-context.json", recoveryCanonical(oldContext))
	newContext := repairWithout(oldContext)
	newContext["operational_release_id"], newContext["exact_image_digest"], newContext["roster_reference"] = "daily-test", p.metadata["image_digest"], newRoster
	if changed {
		newContext["plan_reference"] = recoveryObject{"path": "workspace/automation/definitions/paper-day-plan-9.0.0.yaml", "sha256": strings.Repeat("d", 64)}
	}
	contextRef := publish("contexts/daily-test.json", newContext, true)
	strategy := recoveryObject{"strategy_id": "fixed", "strategy_version": "1.0.0", "operational_release_id": "fixture-release", "maximum_total_contracts": 1}
	oldStrategy := publish("contexts/fixture-strategy.json", strategy, false)
	strategy["operational_release_id"] = "daily-test"
	if changed {
		strategy["strategy_version"] = "2.0.0"
	}
	newStrategy := publish("contexts/daily-strategy.json", strategy, true)
	program := recoveryObject{"task_id": "fixture-portfolio", "operational_release_id": "fixture-release", "exact_image_digest": recoveryTestImage, "strategy_contexts": []any{oldStrategy}, "expires_at": oldContext["expires_at"]}
	publish("contexts/fixture-release-portfolio-program.json", program, false)
	program["operational_release_id"], program["exact_image_digest"], program["strategy_contexts"] = "daily-test", p.metadata["image_digest"], []any{newStrategy}
	programRef := publish("contexts/daily-test-portfolio-program.json", program, true)
	entry := recoveryObject{"authority": recoveryObject{"maximum_total_contracts": 2, "simulation": true, "live_effect": "none"}}
	publish("experimental-paper-entries/fixture-release.json", entry, false)
	if changed {
		entry = recoveryObject{"authority": recoveryObject{"maximum_total_contracts": 4, "simulation": true, "live_effect": "none"}}
	}
	entryRef := publish("experimental-paper-entries/daily-test.json", entry, true)
	manifest := publish("releases/daily-test.yaml", recoveryObject{"release_id": "daily-test"}, true)
	p.metadata["context_reference"], p.metadata["portfolio_program_reference"], p.metadata["portfolio_program"], p.metadata["entry_path"], p.metadata["manifest_path"], p.metadata["artifacts"] = contextRef, programRef, program, entryRef["path"], manifest["path"], refs
	if err := repairWrite(filepath.Join(p.d.dailyCandidates, "daily-test/prepared.json"), recoveryCanonical(p.metadata)); err != nil {
		t.Fatal(err)
	}
}
func TestPairedUpgradePreservesOldActiveStateAndReplayDoesNotResumeOwnerPause(t *testing.T) {
	p, host, raw := newUpgradeFixture(t)
	result, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
	if err != nil || result["status"] != "paper_upgrade_applied" || result["paper_was_active"] != true || !recoveryEqual(result["target"], upgradeDerivedTarget(p)) {
		t.Fatal(result, err)
	}
	binding, _, err := p.d.recovery.bindings(context.Background())
	if err != nil || !upgradeBindingMatches(upgradeDerivedTarget(p), binding) {
		t.Fatal("echoed target differs from the active binding", binding, err)
	}
	for name, active := range p.timers {
		if active != (name == "aiql-portfolio-paper-tick") {
			t.Fatal(name, active)
		}
	}
	p.paused()
	p.f.calls = nil
	result, err = p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
	if err != nil || result["status"] != "already_applied" || !recoveryEqual(result["target"], upgradeDerivedTarget(p)) {
		t.Fatal(result, err)
	}
	for _, c := range p.f.calls {
		if c.Name == "systemctl" && recoveryHas([]string{"enable", "disable", "start", "stop", "daemon-reload"}, c.Args[0]) {
			t.Fatal("replay mutated Owner pause", c.Args)
		}
	}
}

// A paired upgrade takes the prepared Release as migrate-daily does, so a new
// day plan, strategy version or entry authority does not refuse it.
func TestPairedUpgradeAcceptsATargetWithChangedBindings(t *testing.T) {
	p, host, raw := newUpgradeFixtureScope(t, time.Time{}, "", true)
	result, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
	if err != nil || result["status"] != "paper_upgrade_applied" || !recoveryEqual(result["target"], upgradeDerivedTarget(p)) {
		t.Fatal(result, err)
	}
	binding, _, err := p.d.recovery.bindings(context.Background())
	if err != nil || !upgradeBindingMatches(upgradeDerivedTarget(p), binding) {
		t.Fatal(binding, err)
	}
}
func TestPairedUpgradeKnownFailureRestoresHostAndExactOldThreeTimers(t *testing.T) {
	p, host, raw := newUpgradeFixture(t)
	installer, _ := NewInstaller(p.d.cfg)
	binary, _ := installer.target("/usr/local/bin/aiql-agent-paper")
	before, _ := os.ReadFile(binary)
	p.failure = "rehearse-selector"
	result, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
	if err == nil || result["original_restored"] != true {
		t.Fatal(result, err)
	}
	after, _ := os.ReadFile(binary)
	if string(after) != string(before) {
		t.Fatal("old Host not restored")
	}
	for _, name := range []string{"aiql-agent-paper-decision-premarket", "aiql-agent-paper-decision-intraday", "aiql-portfolio-paper-tick"} {
		if !p.timers[name] {
			t.Fatal("original timer lost", name)
		}
	}
}
func TestPairedUpgradeUnknownMutationRetainsHostBackupAndNeverReplays(t *testing.T) {
	p, host, raw := newUpgradeFixture(t)
	base := p.d.cfg.Runner
	lost := false
	p.d.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
		result, err := base.Run(ctx, c)
		if !lost && strings.Contains(strings.Join(c.Args, " "), "paper-day activate") {
			lost = true
			return result, context.DeadlineExceeded
		}
		return result, err
	})
	result, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
	if !lost || err == nil || result["requires_recovery"] != true || !recoveryExists(p.d.gate) || !recoveryExists(p.d.pendingPath) || !recoveryExists(filepath.Join(p.d.cfg.StateDir, "host-control-install.pending.json")) {
		t.Fatal(result, err)
	}
	p.assertNoRisk(t)
	count := p.releases
	result, err = p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
	if err == nil || result["requires_recovery"] != true || p.releases != count {
		t.Fatal("unknown attempt replayed", result, err)
	}
}
func TestPairedUpgradeRejectsExpiredOrChangedBindingBeforeAnyPause(t *testing.T) {
	for _, field := range []string{"expires_at", "validity_over_cap", "expected_before", "target", "target_release", "target_legacy_hashes", "prepared_context_changed", "prepared_reference_hash_differs", "host_bundle_sha256"} {
		t.Run(field, func(t *testing.T) {
			p, host, raw := newUpgradeFixture(t)
			body, _ := recoveryJSON(raw)
			switch field {
			case "expires_at":
				body[field] = p.f.now.Format(time.RFC3339)
			case "validity_over_cap":
				body["expires_at"] = p.f.now.Add(upgradeRequestValidityCap + time.Second).Format(time.RFC3339)
			case "host_bundle_sha256":
				body[field] = strings.Repeat("f", 64)
			case "target_release":
				recoveryMap(body["target"])["release_id"] = "fixture-release"
			case "target_legacy_hashes":
				// The former four-field target is not a second accepted contract.
				target := recoveryMap(body["target"])
				for key, value := range upgradeDerivedTarget(p) {
					target[key] = value
				}
			case "prepared_context_changed":
				ref := recoveryMap(p.metadata["context_reference"])
				source := filepath.Join(p.d.dailyCandidates, "daily-test/runtime-control", strings.TrimPrefix(recoveryString(ref, "path"), "workspace/automation/runtime-control/"))
				if err := repairWrite(source, []byte("{\"changed\":true}\n")); err != nil {
					t.Fatal(err)
				}
			case "prepared_reference_hash_differs":
				// Every artifact still verifies, but the Context reference names
				// other bytes; the derived hash must never be echoed unverified.
				p.metadata["context_reference"] = recoveryObject{"path": recoveryMap(p.metadata["context_reference"])["path"], "sha256": strings.Repeat("e", 64)}
				if err := repairWrite(filepath.Join(p.d.dailyCandidates, "daily-test/prepared.json"), recoveryCanonical(p.metadata)); err != nil {
					t.Fatal(err)
				}
			default:
				binding := recoveryMap(body[field])
				binding["image_digest"] = strings.Replace(recoveryTestImage, strings.Repeat("a", 64), strings.Repeat("f", 64), 1)
			}
			if _, err := p.d.Upgrade(context.Background(), host.bundle, host.config, recoveryCanonical(body)); err == nil {
				t.Fatal("changed exact request accepted")
			}
			if p.releases != 0 || recoveryExists(p.d.pendingPath) {
				t.Fatal("mutated before precheck")
			}
			p.f.assertNoToggle()
		})
	}
}
func TestPairedUpgradeRefusesARetiredTrialTimerStillActive(t *testing.T) {
	p, host, raw := newUpgradeFixture(t)
	p.timers["aiql-qualified-paper-trial-session"] = true
	p.f.calls = nil
	result, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
	if err == nil || !strings.Contains(err.Error(), "paper_upgrade_trial_active") {
		t.Fatal("an active retired Trial timer was taken over as daily Paper", result, err)
	}
	for _, c := range p.f.calls {
		if c.Name == "systemctl" && recoveryHas([]string{"enable", "disable", "start", "stop", "daemon-reload"}, c.Args[0]) {
			t.Fatal("refusal mutated timers", c.Args)
		}
	}
}
