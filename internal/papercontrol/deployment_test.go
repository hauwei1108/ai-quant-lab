package papercontrol

import (
	"context"
	"encoding/base64"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

type deploymentFixture struct {
	f                                         *recoveryFixture
	d                                         *Deployment
	timers                                    map[string]bool
	mounts                                    []deploymentMount
	finmind, healthy                          bool
	selector                                  []byte
	metadata                                  recoveryObject
	trialRequest                              recoveryObject
	failure                                   string
	releaseTimeout, unsafeBroker, foreignUnit bool
	crash                                     string
	applies, releases, records                int
	oldUnits                                  recoveryObject
}

func newDeploymentFixture(t *testing.T) *deploymentFixture {
	t.Helper()
	f := newRecoveryFixture(t)
	f.now = time.Date(2026, 10, 1, 14, 5, 0, 0, f.now.Location())
	p := &deploymentFixture{f: f, timers: map[string]bool{}, mounts: []deploymentMount{}, finmind: true, healthy: true}
	cfg := f.r.cfg
	cfg.Tools = "/usr/local/bin/aiql-paper-tools"
	cfg.Configuration = map[string]string{"runtime_state_dir": filepath.Join(cfg.Root, "mirror"), "systemd_dir": filepath.Join(cfg.Root, "systemd")}
	cfg.Runner = recoveryTestRunner(f.run)
	var err error
	p.d, err = NewDeployment(cfg)
	if err != nil {
		t.Fatal(err)
	}
	previousApply := applyPaper
	applyPaper = p.applyPaper
	t.Cleanup(func() { applyPaper = previousApply })
	for _, name := range deploymentTimerNames() {
		p.timers[name] = recoveryHas([]string{"aiql-agent-paper-decision-premarket", "aiql-agent-paper-decision-intraday", "aiql-portfolio-paper-tick"}, name)
	}
	for _, name := range deploymentUnitFiles() {
		path := filepath.Join(p.d.systemd, name)
		if err = repairWrite(path, []byte("[Unit]\nDescription=original "+name+"\n")); err != nil {
			t.Fatal(err)
		}
	}
	p.oldUnits, _ = p.d.unitFiles()
	f.write("paper-selector/current.json", []byte(`{"paper_selector_schema_version":1,"version":"1.0.0"}`))
	p.prepareDaily()
	p.prepareTrial()
	f.override = p.run
	return p
}
func (p *deploymentFixture) prepareDaily() {
	p.selector = []byte(`{"paper_selector_schema_version":1,"version":"2.0.0"}`)
	newImage := strings.Replace(recoveryTestImage, strings.Repeat("a", 64), strings.Repeat("c", 64), 1)
	directory := filepath.Join(p.d.dailyCandidates, "daily-test")
	refs := []any{}
	publish := func(relative string, value any) recoveryObject {
		raw := recoveryCanonical(value)
		ref := recoveryObject{"path": "workspace/automation/runtime-control/" + relative, "sha256": recoveryHash(raw)}
		if err := repairWrite(filepath.Join(directory, "runtime-control", relative), raw); err != nil {
			p.f.t.Fatal(err)
		}
		refs = append(refs, ref)
		return ref
	}
	c := recoveryObject{"daily_context_schema_version": 1, "mode": "paper", "status": "active", "operational_release_id": "daily-test", "exact_image_digest": newImage, "not_before": p.f.now.Add(-time.Hour).Format(time.RFC3339), "expires_at": p.f.now.Add(72 * time.Hour).Format(time.RFC3339)}
	contextRef := publish("contexts/daily-test.json", c)
	program := recoveryObject{"operational_release_id": "daily-test", "exact_image_digest": newImage, "strategy_contexts": []any{recoveryObject{"fixture": "day"}, recoveryObject{"fixture": "night"}}}
	programRef := publish("contexts/daily-test-portfolio-program.json", program)
	manifest := publish("releases/daily-test.yaml", recoveryObject{"release_id": "daily-test"})
	entry := publish("experimental-paper-entries/daily-test.json", recoveryObject{"simulation": true})
	p.metadata = recoveryObject{"portfolio_candidate_schema_version": 2, "release_id": "daily-test", "image_digest": newImage, "context_reference": contextRef, "portfolio_program": program, "portfolio_program_reference": programRef, "manifest_path": manifest["path"], "entry_path": entry["path"], "artifacts": refs, "selector": recoveryObject{"path": "selector.json", "sha256": recoveryHash(p.selector)}}
	if err := repairWrite(filepath.Join(directory, "selector.json"), p.selector); err != nil {
		p.f.t.Fatal(err)
	}
	if err := repairWrite(filepath.Join(directory, "prepared.json"), recoveryCanonical(p.metadata)); err != nil {
		p.f.t.Fatal(err)
	}
}
func (p *deploymentFixture) prepareTrial() {
	ref := func(path string, raw []byte) recoveryObject {
		return recoveryObject{"path": path, "sha256": recoveryHash(raw)}
	}
	signalPath, contractPath := "workspace/research/cycles/fixture/signal.yaml", "workspace/research/cycles/fixture/contract.yaml"
	signal, contract := []byte("protective_stop_points: 380\n"), []byte("status: frozen\n")
	signalRef, contractRef := ref(signalPath, signal), ref(contractPath, contract)
	admission := recoveryCanonical(recoveryObject{"assessment": recoveryObject{"strategy_id": "sector", "version": "0.1.1", "paper_signal_config_reference": signalRef, "data_contract_reference": contractRef}})
	admissionPath := "workspace/validation/provisional-paper/sector-0.1.1.json"
	c := recoveryObject{"eligible_strategy_id": "sector", "eligible_strategy_version": "0.1.1", "trial_date": "2026-10-02", "exact_image_digest": recoveryTestImage, "operational_release_id": "paper-test", "qualification_reference": ref(admissionPath, admission), "paper_signal_config_reference": signalRef}
	files := map[string][]byte{"strategies/library/sector/0.1.1.yaml": []byte("strategy_id: sector\nversion: 0.1.1\n"), "strategies/state/sector/0.1.1.json": []byte(`{"strategy_id":"sector","version":"0.1.1"}`), admissionPath: admission, signalPath: signal, contractPath: contract}
	assets := []any{}
	directory := filepath.Join(p.d.candidates, "paper-test", strings.Repeat("1", 32))
	for path, raw := range files {
		asset := ref(path, raw)
		asset["content_base64"] = base64.StdEncoding.EncodeToString(raw)
		assets = append(assets, asset)
		if err := repairWrite(filepath.Join(directory, "assets", recoveryHash(raw)+".data"), raw); err != nil {
			p.f.t.Fatal(err)
		}
	}
	request := recoveryObject{"runtime_context": c, "strategy_assets": assets}
	raw := recoveryCanonical(request)
	contextRaw := recoveryCanonical(c)
	if err := repairWrite(filepath.Join(directory, "request.json"), raw); err != nil {
		p.f.t.Fatal(err)
	}
	if err := repairWrite(filepath.Join(directory, "runtime-control/contexts/paper-test.json"), contextRaw); err != nil {
		p.f.t.Fatal(err)
	}
	receipt := recoveryObject{"configuration_sha256": recoveryHash(raw), "active_context": recoveryObject{"path": "workspace/automation/runtime-control/contexts/paper-test.json", "sha256": recoveryHash(contextRaw)}, "image": recoveryObject{"bound_digest": recoveryTestImage}}
	receiptRaw := recoveryCanonical(receipt)
	if err := repairWrite(filepath.Join(directory, "qa/evidence/native-trial/paper-test", strings.Repeat("1", 32), "receipt.json"), receiptRaw); err != nil {
		p.f.t.Fatal(err)
	}
	accepted := recoveryObject{"state": "candidate_verified", "release_id": "paper-test", "timers_activated": false, "receipt_sha256": recoveryHash(receiptRaw), "qa_decision": "workspace/qa/decisions/test.json"}
	for relative, value := range map[string]any{"attestation/finalized.json": accepted, "finalize-results/test.json": recoveryObject{}, "finalize-decisions/test.json": recoveryObject{}} {
		if err := repairWrite(filepath.Join(directory, relative), recoveryCanonical(value)); err != nil {
			p.f.t.Fatal(err)
		}
	}
	p.trialRequest = recoveryObject{"strategy_id": "sector", "strategy_version": "0.1.1", "trial_date": "2026-10-02"}
}
func (p *deploymentFixture) hit(phase string) (CommandResult, bool) {
	if p.crash == phase {
		p.crash = ""
		panic("isolated crash")
	}
	if p.failure == phase {
		p.failure = ""
		return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, true
	}
	return CommandResult{}, false
}

// applyPaper stands in for the Go-native apply: it records the release, stages
// the unit replacement the fixture's Paper release makes, writes the pointer
// and injects the configured failure, timeout or crash.
func (p *deploymentFixture) applyPaper(d *Deployment, _ context.Context, image string, configurationOnly bool) error {
	f := p.f
	if p.releaseTimeout && !configurationOnly {
		p.releaseTimeout = false
		return unsafeDeployment("paper_release_terminal_unknown")
	}
	if configurationOnly {
		p.applies++
		if _, ok := p.hit("apply"); ok {
			p.healthy = false
			return fail("paper_configuration_apply_failed")
		}
		p.healthy = true
		p.mounts = []deploymentMount{}
		if recoveryExists(p.d.pointer) {
			pointer, _ := repairObject(p.d.pointer)
			mounts, err := p.d.configurationMounts(filepath.Join(p.d.candidates, filepath.FromSlash(recoveryString(pointer, "candidate"))))
			if err != nil {
				f.t.Fatal(err)
			}
			p.mounts = mounts
		}
		return nil
	}
	p.releases++
	// The production installer stages this bounded mutation before touching
	// files, so a kill immediately after release remains attributable.
	changes := map[string]UnitReplacement{}
	if image != recoveryTestImage {
		changes["aiql-agent-paper-decision-premarket.timer"] = UnitReplacement{Remove: true}
		changes["aiql-agent-paper-decision-intraday.timer"] = UnitReplacement{Remove: true}
		mode, _ := recoveryInt(recoveryMap(p.oldUnits["aiql-portfolio-paper-tick.service"])["mode"])
		changes["aiql-portfolio-paper-tick.service"] = UnitReplacement{Content: []byte("[Service]\nExecStart=new-go-control\n"), Mode: os.FileMode(mode)}
	} else {
		for name, value := range p.oldUnits {
			raw, _ := base64.StdEncoding.DecodeString(recoveryString(recoveryMap(value), "content_base64"))
			mode, _ := recoveryInt(recoveryMap(value)["mode"])
			changes[name] = UnitReplacement{Content: raw, Mode: os.FileMode(mode)}
		}
	}
	if err := d.StageUnitReplacement(changes); err != nil {
		f.t.Fatal(err)
	}
	f.image = image
	f.write("deployments/paper.current", []byte(f.image))
	if f.image != recoveryTestImage {
		for _, name := range []string{"aiql-agent-paper-decision-premarket.timer", "aiql-agent-paper-decision-intraday.timer"} {
			_ = os.Remove(filepath.Join(p.d.systemd, name))
		}
		_ = repairWrite(filepath.Join(p.d.systemd, "aiql-portfolio-paper-tick.service"), []byte("[Service]\nExecStart=new-go-control\n"))
	} else {
		for name, value := range p.oldUnits {
			raw, _ := base64.StdEncoding.DecodeString(recoveryString(recoveryMap(value), "content_base64"))
			_ = repairWrite(filepath.Join(p.d.systemd, name), raw)
		}
	}
	if _, ok := p.hit("release"); ok {
		return fail("paper_release_failed")
	}
	return nil
}
func (p *deploymentFixture) run(c Command) (CommandResult, bool) {
	f := p.f
	text := strings.Join(append([]string{c.Name}, c.Args...), " ")
	str := func(raw string) (CommandResult, bool) { return CommandResult{Stdout: []byte(raw)}, true }
	if c.Name == "docker" && len(c.Args) > 2 && c.Args[0] == "inspect" && c.Args[2] == "{{.Image}}" {
		return str(p.f.image)
	}
	if c.Name == "docker" && len(c.Args) > 2 && c.Args[0] == "inspect" && c.Args[2] == "{{.Id}}|{{.State.Running}}" {
		return str(fmt.Sprintf("%064x|true", p.releases+p.applies+1))
	}
	if c.Name == "docker" && len(c.Args) > 0 && c.Args[0] == "ps" {
		return str("")
	}
	if c.Name == "systemctl" && len(c.Args) == 2 && c.Args[0] == "start" && c.Args[1] == "aiql-watchdog.timer" {
		return str("")
	}
	if c.Name == "systemctl" && c.Args[0] == "show" {
		blocks := []string{}
		for _, unit := range c.Args[1 : len(c.Args)-1] {
			name := strings.TrimSuffix(unit, ".timer")
			active, file, load := "inactive", "disabled", "loaded"
			if strings.HasSuffix(unit, ".timer") {
				if unit == repairReview {
					if f.review {
						active, file = "active", "enabled"
					}
				} else if p.timers[name] {
					active, file = "active", "enabled"
				}
				if unit != repairReview && !recoveryExists(filepath.Join(p.d.systemd, unit)) {
					load = "not-found"
				}
			} else if unit == "aiql-host-broker.service" {
				active = "active"
			}
			blocks = append(blocks, fmt.Sprintf("Id=%s\nLoadState=%s\nUnitFileState=%s\nActiveState=%s\nJob=0\nInvocationID=original\nResult=success\nExecMainStatus=0", unit, load, file, active))
		}
		return str(strings.Join(blocks, "\n\n"))
	}
	if c.Name == "systemctl" && (c.Args[0] == "enable" || c.Args[0] == "disable") {
		enable := c.Args[0] == "enable"
		for i, unit := range c.Args[2:] {
			if unit == repairReview {
				f.review = enable
			} else {
				p.timers[strings.TrimSuffix(unit, ".timer")] = enable
			}
			if enable && i == 0 {
				if out, ok := p.hit("timer"); ok {
					return out, true
				}
			}
		}
		return str("")
	}
	if c.Name == "systemctl" && c.Args[0] == "daemon-reload" {
		return str("")
	}
	if c.Name == "docker" && c.Args[0] == "inspect" && (len(c.Args) < 2 || c.Args[1] != "--format") {
		if !p.healthy {
			return CommandResult{ExitCode: 1}, true
		}
		mounts := []any{}
		for _, m := range p.mounts {
			mounts = append(mounts, recoveryObject{"Source": m.Source, "Destination": m.Target, "RW": false})
		}
		if p.finmind {
			mounts = append(mounts, recoveryObject{"Source": "/run/aiql-secrets/FINMIND_TOKEN", "Destination": "/run/secrets/FINMIND_TOKEN", "RW": false})
		}
		container := recoveryObject{"State": recoveryObject{"Status": "running", "Health": recoveryObject{"Status": "healthy"}}, "Image": f.image, "Config": recoveryObject{"Image": f.image}, "Mounts": mounts}
		list := []any{container}
		if recoveryHas(c.Args, "aiql-live") {
			list = append(list, recoveryObject{"State": recoveryObject{"Status": "exited"}})
		}
		return recoveryTestObject(list), true
	}
	if strings.Contains(text, "/opt/aiql/tools/ops/bin/ops.py") {
		data := recoveryObject{"state": "canary", "event_id": "fixture"}
		if recoveryHas(c.Args, "switch-capability") {
			data = recoveryObject{"configuration_switch_version": 1, "configuration_files": 5, "image_digest": f.image}
			if out, ok := p.hit("capability"); ok {
				return out, true
			}
		}
		if recoveryHas(c.Args, "admit") || recoveryHas(c.Args, "activate-experimental-paper") {
			if out, ok := p.hit("admit"); ok {
				return out, true
			}
		}
		if recoveryHas(c.Args, "switch-event") {
			if out, ok := p.hit("record"); ok {
				return out, true
			}
			p.records++
		}
		return recoveryTestObject(recoveryObject{"status": "ok", "data": data}), true
	}
	if strings.Contains(text, "paper-day activate") {
		if out, ok := p.hit("activate"); ok {
			return out, true
		}
		raw, err := deploymentRead(filepath.Join(p.d.runtime, "agent-paper-control-context.pending.json"), 128*1024)
		if err != nil {
			f.t.Fatal(err)
		}
		if err = p.d.write(filepath.Join(p.d.runtime, deploymentContexts[0]), raw); err != nil {
			f.t.Fatal(err)
		}
		return recoveryTestObject(recoveryObject{"status": "active"}), true
	}
	if strings.Contains(text, "paper-day rehearse-control") {
		if out, ok := p.hit("control"); ok {
			return out, true
		}
		return recoveryTestObject(recoveryObject{"status": "passed"}), true
	}
	if strings.Contains(text, "paper-portfolio status") || strings.Contains(text, "paper-portfolio reconcile") {
		if out, ok := p.hit("terminal"); ok {
			return out, true
		}
		status := "observed"
		if recoveryHas(c.Args, "reconcile") {
			status = "reconciled"
		}
		release := "fixture-release"
		programHash := strings.Repeat("b", 64)
		for i, arg := range c.Args {
			if arg == "--task-context" && i+1 < len(c.Args) && strings.Contains(c.Args[i+1], "daily-test") {
				release = "daily-test"
				programHash = recoveryString(recoveryMap(p.metadata["portfolio_program_reference"]), "sha256")
			}
		}
		return recoveryTestObject(recoveryObject{"status": status, "release_id": release, "program_sha256": programHash, "pending_order": f.pending, "day_lane_flat": !f.dayHeld, "multi_day_held": f.multiHeld, "simulation": true, "live_effect": "none"}), true
	}
	if strings.Contains(text, "paper-portfolio flat-proof") {
		return recoveryTestObject(recoveryObject{"status": "observed", "day_lane_flat": !f.dayHeld, "multi_day_held": f.multiHeld, "pending_order": f.pending, "ledger_initialized": true, "ledger_revision": 1, "transaction_authority": false, "simulation": true, "live_effect": "none"}), true
	}
	if strings.Contains(text, "sha256sum /opt/aiql/workspace/automation/selector/") {
		return str(recoveryHash(p.selector) + "  /opt/aiql/workspace/automation/selector/paper-selector-2.0.0.json")
	}
	if c.Name == p.d.cfg.Tools {
		if out, ok := p.hit(c.Args[0]); ok {
			return out, true
		}
		switch c.Args[0] {
		case "rehearse-selector":
			if p.foreignUnit {
				_ = repairWrite(filepath.Join(p.d.systemd, "aiql-portfolio-paper-tick.service"), []byte("foreign operator unit\n"))
				return CommandResult{ExitCode: 1}, true
			}
			return str(deploymentValidSelectorEvidence())
		case "rehearse-offsession":
			v := recoveryObject{"status": "passed", "execution_scope": "isolated_selection_and_acceptance", "trading_date": c.Args[3], "replay_anchor": f.now.Format(time.DateOnly), "replay_age_days": 1, "selector_version": "2.0.0", "regime_binding_version": "2.1.0", "decision_action": "cash", "strategy_eligibility_verified": true, "historical_regime_binding_verified": true, "canonical_shadow_reused": false, "proposal_sha256": strings.Repeat("b", 64), "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
			return str("Off-session selector replay evidence " + strings.TrimSpace(string(recoveryCanonical(v))))
		case "rehearse-night":
			return recoveryTestObject(recoveryObject{"status": "night_input_rehearsal_passed", "image_digest": f.image, "signal_date": c.Args[1], "trading_date": "2026-10-01", "strategy_id": "tmf-day-price-shock-night-reversal", "strategy_version": "0.2.0", "signal": "flat", "evidence_mode": "historical-rehearsal", "regime_direction": "Bull", "orders_submitted": 0, "canonical_decision_changed": false, "simulation": true, "live_effect": "none"}), true
		}
	}
	return CommandResult{}, false
}
func deploymentValidSelectorEvidence() string {
	active := recoveryObject{"status": "passed", "execution_scope": "isolated_active_selection_and_acceptance", "selector_version": "2.0.0", "regime_spec_version": "2.1.0", "proposal_action": "cash", "decision_action": "cash", "active_regime_verified": false, "strategy_eligibility_verified": false, "cash_path_verified": true, "proposal_sha256": strings.Repeat("b", 64), "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "simulation": true, "live_effect": "none"}
	observation := recoveryObject{"regime_shadow_observation_schema_version": 1, "status": "not_observed", "reason": "shadow_indicators_unavailable", "trading_date": "2026-10-01", "source_product": "TX", "active_regime_observed": false, "spec_id": "", "spec_version": "", "spec_sha256": "", "selector_effect": "none", "paper_effect": "none", "live_effect": "none"}
	regime := recoveryObject{"status": "not_observed", "observation": observation, "transaction_authority": false, "live_effect": "none"}
	return "Active selector rehearsal evidence " + strings.TrimSpace(string(recoveryCanonical(active))) + "\nRegime shadow rehearsal evidence " + strings.TrimSpace(string(recoveryCanonical(regime))) + "\n"
}
func (p *deploymentFixture) paused() {
	for name := range p.timers {
		p.timers[name] = false
	}
}
func (p *deploymentFixture) assertNoRisk(t *testing.T) {
	t.Helper()
	for _, active := range p.timers {
		if active {
			t.Fatal("risk timer remained active")
		}
	}
}

func TestDeploymentToolsCallsReceiveTheAdapterEnvironment(t *testing.T) {
	p := newDeploymentFixture(t)
	p.d.cfg.Configuration["PROJECT_NAME"] = "fixture"
	p.d.cfg.Configuration["SECRETS_DIR"] = "/etc/aiql/secrets"
	p.d.cfg.Configuration["OPENAI_SECRET"] = "must-not-leak"
	var seen []string
	previous := p.f.override
	p.f.override = func(c Command) (CommandResult, bool) {
		if c.Name == p.d.cfg.Tools && len(c.Args) > 0 && c.Args[0] == "rehearse-night" {
			seen = c.Env
			return CommandResult{Stdout: []byte(`{"status":"ok"}`)}, true
		}
		return previous(c)
	}
	if _, err := p.d.call(context.Background(), []string{p.d.cfg.Tools, "rehearse-night", "2026-10-01"}, nil, "paper_night_rehearsal_failed", true); err != nil {
		t.Fatal(err)
	}
	want := []string{"AIQL_PAPER_CONTAINER=aiql-operational", "PROJECT_NAME=fixture", "SECRETS_DIR=/etc/aiql/secrets"}
	if strings.Join(seen, "\n") != strings.Join(want, "\n") {
		t.Fatalf("env=%q", seen)
	}
}

// positionAtPause makes a position appear only once timers are being paused,
// i.e. after the pre-mutation flat check has passed.
func (p *deploymentFixture) positionAtPause() func() {
	previous := p.f.override
	p.f.override = func(c Command) (CommandResult, bool) {
		if c.Name == "systemctl" && len(c.Args) > 0 && c.Args[0] == "disable" {
			p.f.positions = 1
		}
		return previous(c)
	}
	return func() { p.f.override = previous }
}

func TestDeploymentRefusesNonFlatAccountBeforeAnyPause(t *testing.T) {
	for _, operation := range []string{"migrate", "switch", "release", "upgrade"} {
		t.Run(operation, func(t *testing.T) {
			var p *deploymentFixture
			var run func() (DeploymentResult, error)
			switch operation {
			case "migrate":
				p = newDeploymentFixture(t)
				run = func() (DeploymentResult, error) { return p.d.Migrate(context.Background(), "daily-test") }
			case "switch":
				p = newDeploymentFixture(t)
				run = func() (DeploymentResult, error) {
					return p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
				}
			case "release":
				p, _, _ = newUpgradeFixture(t)
				run = func() (DeploymentResult, error) { return p.d.Release(context.Background(), recoveryTestImage) }
			case "upgrade":
				var host *installFixture
				var raw []byte
				p, host, raw = newUpgradeFixture(t)
				run = func() (DeploymentResult, error) {
					return p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
				}
			}
			timers := map[string]bool{}
			for name, active := range p.timers {
				timers[name] = active
			}
			original, _ := os.ReadFile(p.f.r.contextPath)
			p.f.positions = 1
			paused := false
			previous := p.f.override
			p.f.override = func(c Command) (CommandResult, bool) {
				if c.Name == "systemctl" && len(c.Args) > 0 && c.Args[0] == "disable" {
					paused = true
				}
				return previous(c)
			}
			_, err := run()
			var failure *Failure
			if !errors.As(err, &failure) || failure.Code != "paper_not_flat_before_pause" || deploymentUnsafeError(err) {
				t.Fatalf("want plain paper_not_flat_before_pause, got %v", err)
			}
			if paused || recoveryExists(p.d.gate) || recoveryExists(p.d.pendingPath) || p.releases != 0 || p.applies != 0 {
				t.Fatal("non-flat account mutated timers, Gate, pending state or image")
			}
			for name, active := range timers {
				if p.timers[name] != active {
					t.Fatal("timer changed", name)
				}
			}
			current, _ := os.ReadFile(p.f.r.contextPath)
			if string(current) != string(original) {
				t.Fatal("context changed")
			}
		})
	}
}

func TestDeploymentPauseWaitsBoundedForARunningTick(t *testing.T) {
	for _, scenario := range []string{"finishes", "stuck"} {
		t.Run(scenario, func(t *testing.T) {
			p := newDeploymentFixture(t)
			p.d.idleWait, p.d.idlePoll = 200*time.Millisecond, time.Millisecond
			running := 3
			if scenario == "stuck" {
				running = 1 << 30
			}
			disabled := false
			previous := p.f.override
			p.f.override = func(c Command) (CommandResult, bool) {
				if c.Name == "systemctl" && len(c.Args) > 0 && c.Args[0] == "disable" {
					disabled = true
				}
				result, ok := previous(c)
				if disabled && ok && c.Name == "systemctl" && c.Args[0] == "show" && recoveryHas(c.Args, "aiql-portfolio-paper-tick.service") && running > 0 {
					running--
					result.Stdout = []byte(strings.Replace(string(result.Stdout), "Id=aiql-portfolio-paper-tick.service\nLoadState=loaded\nUnitFileState=disabled\nActiveState=inactive", "Id=aiql-portfolio-paper-tick.service\nLoadState=loaded\nUnitFileState=disabled\nActiveState=active", 1))
				}
				return result, ok
			}
			err := p.d.pause(context.Background())
			if scenario == "finishes" && (err != nil || running != 0) {
				t.Fatalf("pause did not wait for the tick: %v running=%d", err, running)
			}
			if scenario == "stuck" && deploymentCode(err) != "paper_service_running" {
				t.Fatalf("stuck tick must stay refused after the bound: %v", err)
			}
		})
	}
}

func TestDeploymentDefaultsTheToolsAdapter(t *testing.T) {
	f := newRecoveryFixture(t)
	cfg := f.r.cfg
	cfg.Tools = ""
	d, err := NewDeployment(cfg)
	if err != nil || d.cfg.Tools != "/usr/local/bin/aiql-paper-tools" {
		t.Fatalf("tools=%q err=%v", d.cfg.Tools, err)
	}
}

// A failed flat check names its cause in the public error without exposing
// Broker text: the snapshot classification or the account counts.
func TestDeploymentFlatChecksPublishSnapshotCause(t *testing.T) {
	t.Run("not_flat", func(t *testing.T) {
		p := newDeploymentFixture(t)
		p.f.positions, p.f.activeOrders = 1, 2
		want := map[string]int64{"current_total_contracts": 1, "position_count": 1, "order_count": 0, "active_order_count": 2, "unknown_order_count": 0}
		for _, check := range []struct {
			code string
			err  error
		}{{"paper_not_flat_before_pause", p.d.requireFlatBeforePause(context.Background())}, {"paper_broker_terminal_unknown", p.d.verifyFlat(context.Background())}} {
			public := PublicError(check.err, nil)
			if public.Code != check.code || len(public.Details) != len(want) {
				t.Fatal(check.code, public)
			}
			for key, value := range want {
				if public.Details[key] != value {
					t.Fatal(check.code, key, public.Details)
				}
			}
		}
		if !deploymentUnsafeError(p.d.verifyFlat(context.Background())) || deploymentUnsafeError(p.d.requireFlatBeforePause(context.Background())) {
			t.Fatal("flat checks changed their unsafe classification")
		}
	})
	t.Run("snapshot_error", func(t *testing.T) {
		p := newDeploymentFixture(t)
		p.f.brokerFailure = &Failure{Code: "broker_timeout", Details: map[string]any{"failure_stage": "positions_read", "message": "PRIVATE_SECRET"}}
		precheck := PublicError(p.d.requireFlatBeforePause(context.Background()), nil)
		verify := PublicError(p.d.verifyFlat(context.Background()), nil)
		if precheck.Code != "broker_timeout" || precheck.Details["failure_stage"] != "positions_read" {
			t.Fatal(precheck)
		}
		if verify.Code != "paper_broker_terminal_unknown" || verify.Details["snapshot_error_code"] != "broker_timeout" || verify.Details["failure_stage"] != "positions_read" || len(verify.Details) != 2 {
			t.Fatal(verify)
		}
		if strings.Contains(string(recoveryCanonical([]any{precheck, verify})), "PRIVATE") {
			t.Fatal("Broker text escaped")
		}
	})
	if details := deploymentFlatDetails(nil, errors.New("opaque")); len(details) != 1 || details["snapshot_error_code"] != "unknown" {
		t.Fatal(details)
	}
	if public := PublicError(&deploymentUnsafe{code: "x", details: map[string]any{"snapshot_error_code": "Bad Text", "position_count": int64(-1), "message": "PRIVATE"}}, nil); len(public.Details) != 0 {
		t.Fatal("unclassified details crossed PublicError", public.Details)
	}
}
