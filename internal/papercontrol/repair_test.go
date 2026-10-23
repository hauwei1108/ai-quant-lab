package papercontrol

import (
	"context"
	"database/sql"
	"encoding/base64"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

type repairFixture struct {
	f                          *recoveryFixture
	meta, body, ledger         recoveryObject
	artifacts                  []any
	directory, dayID, target   string
	beforeContext, broker      []byte
	gate                       any
	failAt                     string
	safetyFail, foreignContext bool
	closeCalls, releases       int
	created, admitted          bool
}

func newRepairFixture(t *testing.T) *repairFixture {
	t.Helper()
	f := newRecoveryFixture(t)
	p := &repairFixture{f: f, target: "paired-repair", dayID: "agent-paper-20261001-day-entry"}
	p.directory = filepath.Join(f.r.cfg.Root, "daily-candidates", p.target)
	newImage := strings.Replace(f.image, strings.Repeat("a", 64), strings.Repeat("c", 64), 1)
	contextValue, err := repairObject(f.r.contextPath)
	if err != nil {
		t.Fatal(err)
	}
	oldRoster := p.publish("rosters/fixture-roster.json", recoveryObject{"roster": "same"}, false)
	newRoster := p.publish("rosters/paired-roster.json", recoveryObject{"roster": "same"}, true)
	contextValue["roster_reference"] = oldRoster
	f.write("paper/runtime/agent-paper-runtime-context.json", recoveryCanonical(contextValue))
	oldStrategy := p.publish("contexts/fixture-strategy.json", recoveryObject{"strategy_id": "fixed", "strategy_version": "1", "operational_release_id": "fixture-release", "risk": 4000}, false)
	newStrategy := p.publish("contexts/paired-strategy.json", recoveryObject{"strategy_id": "fixed", "strategy_version": "1", "operational_release_id": p.target, "risk": 4000}, true)
	program := recoveryObject{"task_id": "fixture-portfolio", "operational_release_id": "fixture-release", "exact_image_digest": f.image, "strategy_contexts": []any{oldStrategy}, "expires_at": contextValue["expires_at"]}
	f.write("paper/workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json", recoveryCanonical(program))
	targetProgram := repairWithout(program)
	targetProgram["operational_release_id"] = p.target
	targetProgram["exact_image_digest"] = newImage
	targetProgram["strategy_contexts"] = []any{newStrategy}
	programRef := p.publish("contexts/paired-repair-portfolio-program.json", targetProgram, true)
	targetContext := repairWithout(contextValue)
	targetContext["operational_release_id"] = p.target
	targetContext["exact_image_digest"] = newImage
	targetContext["roster_reference"] = newRoster
	contextRef := p.publish("contexts/paired-repair.json", targetContext, true)
	authority := recoveryObject{"maximum_total_contracts": 1, "live_effect": "none"}
	p.publish("experimental-paper-entries/fixture-release.json", recoveryObject{"authority": authority}, false)
	entryRef := p.publish("experimental-paper-entries/paired-repair.json", recoveryObject{"authority": authority}, true)
	manifestRef := p.publish("releases/paired-repair.yaml", recoveryObject{"fixture": "manifest"}, true)
	selector := []byte(`{"version":"2.0.0"}`)
	f.write("paper-selector/current.json", selector)
	p.meta = recoveryObject{"portfolio_candidate_schema_version": 2, "release_id": p.target, "image_digest": newImage, "context_reference": contextRef, "portfolio_program": targetProgram, "portfolio_program_reference": programRef, "entry_path": entryRef["path"], "manifest_path": manifestRef["path"], "artifacts": p.artifacts, "selector": recoveryObject{"sha256": recoveryHash(selector)}}
	p.saveMeta()
	authorization := []byte(`{"fixture":"immutable authorization"}`)
	f.write("paper/workspace/execution/authorizations/"+p.dayID+".json", authorization)
	p.ledger = recoveryObject{"revision": 1, "state": recoveryObject{"positions": nil}, "pending_order_intent": recoveryObject{"client_order_id": p.dayID, "position_effect": "Open", "lane": "day", "cycle_id": "agent-paper-20261001", "task_id": "portfolio-fixed", "opening": recoveryObject{"PositionID": "day-position", "Lane": "day", "StrategyID": "fixed", "StrategyVersion": "1", "ContractID": "TMF202610", "Side": "short", "Contracts": 1, "PlannedLossTWD": 4000}, "rule_sha256": strings.Repeat("d", 64), "stop_price_points": 49458, "costs_twd": 80, "authorization_sha256": recoveryHash(authorization)}}
	p.appendLedger()
	f.pending = true
	f.positions = 1
	f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("independent safety gate"))
	p.gate, err = f.r.repairGate()
	if err != nil {
		t.Fatal(err)
	}
	p.beforeContext, _ = os.ReadFile(f.r.contextPath)
	p.broker, _ = os.ReadFile(f.r.brokerContext)
	programHash, _ := recoveryDigest(filepath.Join(f.r.paper, "workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json"))
	p.body = recoveryObject{"portfolio_recovery_schema_version": 1, "mode": "repair", "release_id": "fixture-release", "context_sha256": recoveryHash(p.beforeContext), "program_sha256": programHash, "image_digest": f.image, "target_release_id": p.target, "target_image_digest": newImage, "client_order_id": p.dayID, "issued_at": f.now.Add(-10 * time.Second).Format(time.RFC3339Nano), "expires_at": f.now.Add(8 * time.Minute).Format(time.RFC3339Nano)}
	f.override = p.run
	previousApply := applyPaper
	applyPaper = func(d *Deployment, ctx context.Context, image string, configurationOnly bool) error {
		if p.failAt == "apply-paper-image" {
			p.failAt = ""
			return fail("paper_release_failed")
		}
		// The saved repair intent must authorize exactly this image.
		if _, err := d.AuthorizeImage(ctx, image); err != nil {
			p.f.t.Fatal("concrete adapter rejected saved repair", err)
		}
		p.releases++
		p.f.image = image
		p.f.write("deployments/paper.current", []byte(p.f.image))
		if p.foreignContext {
			p.f.write("paper/runtime/agent-paper-runtime-context.json", []byte(`{"foreign":"context"}`))
		}
		return nil
	}
	t.Cleanup(func() { applyPaper = previousApply })
	return p
}
func (p *repairFixture) publish(relative string, value any, candidate bool) recoveryObject {
	raw := recoveryCanonical(value)
	ref := recoveryObject{"path": "workspace/automation/runtime-control/" + relative, "sha256": recoveryHash(raw)}
	root := p.f.r.paper
	path := ref["path"].(string)
	if candidate {
		root = p.directory
		path = "runtime-control/" + relative
	}
	target := filepath.Join(root, filepath.FromSlash(path))
	if err := repairWrite(target, raw); err != nil {
		p.f.t.Fatal(err)
	}
	if candidate {
		p.artifacts = append(p.artifacts, ref)
	}
	return ref
}
func (p *repairFixture) saveMeta() {
	p.f.t.Helper()
	if err := repairWrite(filepath.Join(p.directory, "prepared.json"), recoveryCanonical(p.meta)); err != nil {
		p.f.t.Fatal(err)
	}
}
func (p *repairFixture) appendLedger() {
	p.f.t.Helper()
	path := filepath.Join(p.f.r.paper, "runtime/runtime.sqlite3")
	db, err := sql.Open("sqlite", path)
	if err != nil {
		p.f.t.Fatal(err)
	}
	defer db.Close()
	if _, err = db.Exec("CREATE TABLE IF NOT EXISTS runtime_events(event_sequence INTEGER PRIMARY KEY,event_type TEXT,schedule_id TEXT,payload_json TEXT)"); err != nil {
		p.f.t.Fatal(err)
	}
	_, err = db.Exec("INSERT INTO runtime_events(event_type,schedule_id,payload_json) VALUES ('paper.portfolio_ledger','tmf-paper-portfolio',?)", string(recoveryCanonical(recoveryObject{"portfolio_ledger_schema_version": 1, "ledger": p.ledger})))
	if err != nil {
		p.f.t.Fatal(err)
	}
}
func (p *repairFixture) request(changes recoveryObject) string {
	body := repairWithout(p.body)
	for k, v := range changes {
		body[k] = v
	}
	return base64.RawURLEncoding.EncodeToString(recoveryCanonical(body))
}
func (p *repairFixture) execute() (RecoveryResult, error) {
	return p.f.r.Execute(context.Background(), p.request(nil))
}
func (p *repairFixture) run(c Command) (CommandResult, bool) {
	f := p.f
	text := strings.Join(append([]string{c.Name}, c.Args...), " ")
	if c.Name == "docker" && len(c.Args) > 2 && c.Args[0] == "inspect" && c.Args[2] == "{{.Id}}|{{.State.Running}}" {
		return CommandResult{Stdout: []byte(fmt.Sprintf("%064x|true", p.releases+1))}, true
	}
	if c.Name == "docker" && len(c.Args) > 2 && c.Args[0] == "inspect" && c.Args[2] == "{{.Image}}" {
		return CommandResult{Stdout: []byte(f.image)}, true
	}
	if c.Name == "docker" && len(c.Args) > 0 && c.Args[0] == "ps" {
		return CommandResult{}, true
	}
	if p.failAt != "" && strings.Contains(text, p.failAt) {
		p.failAt = ""
		return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, true
	}
	if strings.Contains(text, "paper-portfolio status") {
		value, err := repairObject(f.r.contextPath)
		if err != nil {
			f.t.Fatal(err)
		}
		release := recoveryString(value, "operational_release_id")
		sha, err := recoveryDigest(filepath.Join(f.r.paper, "workspace/automation/runtime-control/contexts", release+"-portfolio-program.json"))
		if err != nil {
			f.t.Fatal(err)
		}
		return recoveryTestObject(recoveryObject{"status": "observed", "release_id": release, "program_sha256": sha, "revision": p.ledger["revision"], "pending_order": f.pending, "day_lane_flat": !f.dayHeld, "multi_day_held": false, "simulation": true, "live_effect": "none"}), true
	}
	if strings.Contains(text, "execution-reconcile") {
		return recoveryTestObject(recoveryObject{"schema_version": "1", "tool": "broker", "command": "execution-reconcile", "status": "ok", "data": recoveryObject{"mode": "simulation", "client_order_id": p.dayID, "matched": true, "external_state_verified": true, "state": "filled", "production_accessed": false}}), true
	}
	if strings.Contains(text, "execution-status") {
		return recoveryTestObject(recoveryObject{"schema_version": "1", "tool": "broker", "command": "execution-status", "status": "ok", "data": recoveryObject{"mode": "simulation", "client_order_id": p.dayID, "external_state_verified": true, "state": "filled", "production_accessed": false}}), true
	}
	if strings.Contains(text, "/opt/aiql/tools/ops/bin/ops.py") {
		if strings.Contains(text, "release create") {
			p.created = true
		}
		if strings.Contains(text, "activate-experimental-paper") {
			p.admitted = true
		}
		state := "draft"
		release := p.target
		if p.admitted {
			state = "canary"
		}
		if strings.Contains(text, "release verify --release-id fixture-release") {
			release, state = "fixture-release", "canary"
		}
		return recoveryTestObject(recoveryObject{"status": "ok", "data": recoveryObject{"release_id": release, "state": state, "passed": true, "manifest_match": true, "fingerprint_match": true, "semantic_cross_bindings": recoveryObject{"passed": true}}}), true
	}
	if strings.Contains(text, "rehearse-control") {
		return recoveryTestObject(recoveryObject{"status": "passed"}), true
	}
	if strings.Contains(text, "paper-day activate") {
		raw, err := repairRead(filepath.Join(f.r.paper, "runtime/agent-paper-control-context.pending.json"))
		if err != nil {
			f.t.Fatal(err)
		}
		if err = os.WriteFile(f.r.contextPath, raw, 0600); err != nil {
			f.t.Fatal(err)
		}
		return recoveryTestObject(recoveryObject{"status": "active"}), true
	}
	if strings.Contains(text, "paper-portfolio close-day") {
		p.closeCalls++
		if p.safetyFail {
			p.safetyFail = false
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, true
		}
		f.positions = 0
		f.pending = false
		f.dayHeld = false
		p.ledger = recoveryObject{"revision": 2, "state": recoveryObject{"positions": []any{}}}
		p.appendLedger()
		return recoveryTestObject(recoveryObject{"status": "day_lane_flat", "pending_order": false, "day_lane_flat": true, "multi_day_held": false, "simulation": true, "live_effect": "none"}), true
	}
	return CommandResult{}, false
}
func (p *repairFixture) assertPausedAndGate(t *testing.T) {
	t.Helper()
	if p.f.active {
		t.Fatal("trading resumed")
	}
	gate, err := p.f.r.repairGate()
	if err != nil || !recoveryEqual(gate, p.gate) {
		t.Fatal("safety gate changed", err)
	}
	broker, _ := os.ReadFile(p.f.r.brokerContext)
	if string(broker) != string(p.broker) {
		t.Fatal("Broker context changed")
	}
	for _, c := range p.f.calls {
		args := " " + strings.Join(c.Args, " ") + " "
		if strings.Contains(args, " open ") || strings.Contains(args, " open-daily ") {
			t.Fatal("entry replayed")
		}
	}
}

func TestRepairPairedClosureRetainsGateAndNeverResumes(t *testing.T) {
	p := newRepairFixture(t)
	result, err := p.execute()
	if err != nil {
		t.Fatal(err)
	}
	if result["status"] != "portfolio_repaired_paused" || result["safe_for_resume"] != false || result["current_total_contracts"] != int64(0) || p.closeCalls != 1 || p.releases != 1 || !p.f.review {
		t.Fatal(result, p.closeCalls, p.releases)
	}
	p.assertPausedAndGate(t)
	if recoveryExists(filepath.Join(p.f.r.host, "portfolio-repair.pending.json")) {
		t.Fatal("marker remains")
	}
}
func TestRepairRejectsRequestBeforeRelease(t *testing.T) {
	for _, changes := range []recoveryObject{{"client_order_id": "agent-paper-20261001-night-entry"}, {"target_image_digest": strings.Replace(recoveryTestImage, "runtime@", "foreign@", 1)}, {"extra": true}, {"expires_at": "2026-10-01T19:00:00+08:00"}} {
		p := newRepairFixture(t)
		_, err := p.f.r.Execute(context.Background(), p.request(changes))
		if err == nil || p.releases != 0 {
			t.Fatalf("%v %d", err, p.releases)
		}
		p.assertPausedAndGate(t)
	}
}
func TestRepairNonzeroDockerMutationRetainsUnknownPair(t *testing.T) {
	p := newRepairFixture(t)
	p.failAt = "rehearse-control"
	_, err := p.execute()
	recoveryWantCode(t, err, "repair_release_terminal_unknown")
	old, _ := os.ReadFile(p.f.r.contextPath)
	if string(old) != string(p.beforeContext) || p.f.image == recoveryTestImage || p.releases != 1 || p.closeCalls != 0 || p.f.review {
		t.Fatal("unknown pair was rolled back", p.releases, p.closeCalls, p.f.image)
	}
	p.assertPausedAndGate(t)
	if !recoveryExists(filepath.Join(p.f.r.host, "portfolio-repair.pending.json")) {
		t.Fatal("unknown marker missing")
	}
}
func TestRepairFailedSafetyKeepsCapablePairAndRetryDoesNotRelease(t *testing.T) {
	p := newRepairFixture(t)
	p.safetyFail = true
	_, err := p.execute()
	recoveryWantCode(t, err, "repair_safe_close_failed")
	if p.f.image == recoveryTestImage || p.releases != 1 {
		t.Fatal("capable pair lost")
	}
	p.assertPausedAndGate(t)
	result, err := p.execute()
	if err != nil || result["status"] != "portfolio_repaired_paused" || p.releases != 1 || p.closeCalls != 2 {
		t.Fatalf("%v %v releases=%d", result, err, p.releases)
	}
	p.assertPausedAndGate(t)
}
func TestRepairRetryRejectsChangedGateCandidateAndOrder(t *testing.T) {
	for _, which := range []string{"gate", "candidate", "pending", "held"} {
		t.Run(which, func(t *testing.T) {
			p := newRepairFixture(t)
			p.safetyFail = true
			_, err := p.execute()
			if err == nil {
				t.Fatal("expected interruption")
			}
			switch which {
			case "gate":
				_ = os.WriteFile(p.f.r.gate, []byte("foreign gate"), 0600)
			case "candidate":
				p.meta["extra"] = "changed"
				p.saveMeta()
			case "pending":
				pending := recoveryMap(p.ledger["pending_order_intent"])
				pending["client_order_id"] = "foreign"
				p.appendLedger()
			case "held":
				p.ledger = recoveryObject{"revision": 2, "state": recoveryObject{"positions": []any{recoveryObject{"entry_order_id": "foreign"}}}}
				p.appendLedger()
			}
			_, err = p.execute()
			if err == nil || p.closeCalls != 1 {
				t.Fatalf("retry accepted changed %s: %v", which, err)
			}
			if p.releases != 1 {
				t.Fatal("retry redeployed")
			}
		})
	}
}
func TestRepairRejectsProgramStrategyAndRosterScopeChange(t *testing.T) {
	for _, which := range []string{"program", "strategy", "roster", "authority", "selector"} {
		t.Run(which, func(t *testing.T) {
			p := newRepairFixture(t)
			switch which {
			case "program":
				program := recoveryMap(p.meta["portfolio_program"])
				program["maximum_total_contracts"] = 2
				ref := recoveryMap(p.meta["portfolio_program_reference"])
				p.replaceCandidate(ref, program)
			case "strategy":
				program := recoveryMap(p.meta["portfolio_program"])
				refs := program["strategy_contexts"].([]any)
				ref := recoveryMap(refs[0])
				value, _, _ := repairReference(p.directory, ref, true)
				value["risk"] = 6000
				p.replaceCandidate(ref, value)
				p.replaceCandidate(recoveryMap(p.meta["portfolio_program_reference"]), program)
			case "roster":
				contextRef := recoveryMap(p.meta["context_reference"])
				value, _, _ := repairReference(p.directory, contextRef, true)
				ref := recoveryMap(value["roster_reference"])
				p.replaceCandidate(ref, recoveryObject{"roster": "foreign"})
				p.replaceCandidate(contextRef, value)
			case "authority":
				for _, v := range p.artifacts {
					ref := recoveryMap(v)
					if ref["path"] == p.meta["entry_path"] {
						p.replaceCandidate(ref, recoveryObject{"authority": recoveryObject{"maximum_total_contracts": 2}})
					}
				}
			case "selector":
				p.f.write("paper-selector/current.json", []byte(`{"version":"foreign"}`))
			}
			p.saveMeta()
			_, err := p.execute()
			if err == nil || p.releases != 0 {
				t.Fatalf("scope change accepted %s %v", which, err)
			}
			p.assertPausedAndGate(t)
		})
	}
}
func (p *repairFixture) replaceCandidate(ref recoveryObject, value any) {
	raw := recoveryCanonical(value)
	ref["sha256"] = recoveryHash(raw)
	relative := strings.TrimPrefix(recoveryString(ref, "path"), "workspace/automation/runtime-control/")
	if err := repairWrite(filepath.Join(p.directory, "runtime-control", relative), raw); err != nil {
		p.f.t.Fatal(err)
	}
}
func TestRepairUnknownReleaseTerminalPreservesMarkerAndNeverRollsBack(t *testing.T) {
	p := newRepairFixture(t)
	p.failAt = "apply-paper-image"
	_, err := p.execute()
	recoveryWantCode(t, err, "repair_release_terminal_unknown")
	saved, err := repairObject(filepath.Join(p.f.r.host, "portfolio-repair.pending.json"))
	if err != nil || saved["release_terminal_unknown"] != true {
		t.Fatal(saved, err)
	}
	_, err = p.execute()
	recoveryWantCode(t, err, "repair_release_terminal_unknown")
	if p.releases != 0 || p.closeCalls != 0 {
		t.Fatal("blind retry or rollback")
	}
	p.assertPausedAndGate(t)
}
func TestRepairForeignActiveContextIsNotOverwritten(t *testing.T) {
	p := newRepairFixture(t)
	p.foreignContext = true
	_, err := p.execute()
	recoveryWantCode(t, err, "repair_active_context_changed")
	raw, _ := os.ReadFile(p.f.r.contextPath)
	if string(raw) != `{"foreign":"context"}` || p.releases != 1 || p.closeCalls != 0 {
		t.Fatal("foreign context overwritten")
	}
	p.assertPausedAndGate(t)
}
func TestRepairExactHeldPendingCloseAndFlatCanFinish(t *testing.T) {
	for _, state := range []string{"held", "close", "flat"} {
		t.Run(state, func(t *testing.T) {
			p := newRepairFixture(t)
			p.safetyFail = true
			_, err := p.execute()
			if err == nil {
				t.Fatal("expected interrupted safety")
			}
			saved, err := repairObject(filepath.Join(p.f.r.host, "portfolio-repair.pending.json"))
			if err != nil {
				t.Fatal(err)
			}
			identity := recoveryMap(saved["entry_identity"])
			held := repairWithout(identity, "pending_sha256")
			p.ledger = recoveryObject{"revision": 2, "state": recoveryObject{"positions": []any{held}}}
			if state == "close" {
				p.ledger["pending_order_intent"] = recoveryObject{"position_effect": "Close", "client_order_id": "agent-paper-20261001-day-exit", "lane": "day", "task_id": identity["owner_task_id"], "cycle_id": identity["entry_cycle_id"]}
			}
			if state == "flat" {
				p.ledger["state"] = recoveryObject{"positions": []any{}}
			}
			p.appendLedger()
			result, err := p.execute()
			if err != nil || result["status"] != "portfolio_repaired_paused" {
				t.Fatalf("%v %v", result, err)
			}
			if p.releases != 1 {
				t.Fatal("redeployed")
			}
			p.assertPausedAndGate(t)
		})
	}
}

func TestRepairAdmissionLostResponseKeepsMatchedVersionAndBlocksReplay(t *testing.T) {
	for _, stage := range []string{"release create", "activate-experimental-paper", "paper-day activate", "rehearse-control"} {
		t.Run(stage, func(t *testing.T) {
			p := newRepairFixture(t)
			base := p.f.r.cfg.Runner
			lost := false
			p.f.r.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
				result, err := base.Run(ctx, c)
				if err == nil && !lost && strings.Contains(strings.Join(c.Args, " "), stage) {
					lost = true
					return result, context.DeadlineExceeded
				}
				return result, err
			})
			_, err := p.execute()
			recoveryWantCode(t, err, "repair_release_terminal_unknown")
			if !lost || p.releases != 1 || p.closeCalls != 0 {
				t.Fatal("unknown effect was rolled back", p.releases, p.closeCalls)
			}
			saved, err := repairObject(filepath.Join(p.f.r.host, "portfolio-repair.pending.json"))
			if err != nil || saved["release_terminal_unknown"] != true {
				t.Fatal(saved, err)
			}
			_, err = p.execute()
			recoveryWantCode(t, err, "repair_release_terminal_unknown")
			if p.releases != 1 || p.closeCalls != 0 {
				t.Fatal("unknown effect replayed")
			}
			p.assertPausedAndGate(t)
		})
	}
}
