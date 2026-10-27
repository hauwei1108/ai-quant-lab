package papercontrol

import (
	"context"
	"encoding/base64"
	"os"
	"path/filepath"
	"strings"
	"time"
)

func (d *Deployment) activateDaily(ctx context.Context, metadata recoveryObject, request migrationRequest) error {
	if err := d.requirePaused(ctx); err != nil {
		return err
	}
	for _, name := range deploymentContexts {
		for _, dir := range []string{d.runtime, d.mirror} {
			if recoveryExists(filepath.Join(dir, name)) {
				return unsafeDeployment("paper_activation_context_present")
			}
		}
	}
	image, err := deploymentRead(filepath.Join(d.deployments, "paper.current"), 4096)
	if err != nil || strings.TrimSpace(string(image)) != metadata["image_digest"] {
		return fail("paper_activation_image_mismatch")
	}
	for _, value := range metadata["artifacts"].([]any) {
		ref := recoveryMap(value)
		raw, err := d.dailyReference(metadata, ref)
		if err != nil {
			return err
		}
		path := filepath.Join(d.paper, filepath.FromSlash(recoveryString(ref, "path")))
		if recoveryExists(path) {
			current, err := deploymentRead(path, 4*1024*1024)
			if err != nil || string(current) != string(raw) {
				return fail("paper_immutable_artifact_conflict")
			}
		} else if err = d.write(path, raw); err != nil {
			return err
		}
	}
	contextRaw, err := d.dailyReference(metadata, recoveryMap(metadata["context_reference"]))
	if err != nil {
		return err
	}
	contextHost := filepath.Join(d.runtime, "agent-paper-control-context.pending.json")
	// The Go capabilities map host paths to the Paper container through the
	// fixed <root>/paper alias, never the canonical storage path, so they
	// receive the alias of the same file.
	toolContextHost := filepath.Join(d.cfg.Root, "paper", "runtime", "agent-paper-control-context.pending.json")
	contextContainer := "/var/lib/aiql/agent-paper-control-context.pending.json"
	if recoveryExists(contextHost) {
		return unsafeDeployment("paper_control_context_busy")
	}
	if err = d.write(contextHost, contextRaw); err != nil {
		return err
	}
	defer os.Remove(contextHost)
	written, canonicalErr := os.Stat(contextHost)
	alias, aliasErr := os.Stat(toolContextHost)
	if canonicalErr != nil || aliasErr != nil || !os.SameFile(written, alias) {
		return fail("paper_control_context_alias_invalid")
	}
	if _, err = d.ops(ctx, nil, "release", "create", "--manifest", recoveryString(metadata, "manifest_path")); err != nil {
		return err
	}
	selector, err := deploymentRead(d.selector, 32768)
	expected := recoveryString(recoveryMap(metadata["selector"]), "sha256")
	if err != nil || recoveryHash(selector) != expected {
		return fail("paper_selector_active_binding_changed")
	}
	inside, err := d.call(ctx, []string{"docker", "exec", d.cfg.Paper, "sha256sum", "/opt/aiql/workspace/automation/selector/paper-selector-2.0.0.json"}, nil, "paper_selector_image_binding_unavailable", false)
	if err != nil {
		return err
	}
	fields := strings.Fields(string(inside))
	if len(fields) < 1 || fields[0] != expected {
		return fail("paper_selector_image_binding_changed")
	}
	if _, err = d.runtimeCall(ctx, "paper-day", "rehearse-control", "--task-context", contextContainer); err != nil {
		return err
	}
	offsession := request.NightInputDate != "" && request.NightInputDate != d.recovery.now().Format(time.DateOnly)
	var raw []byte
	if offsession {
		raw, err = d.capability(ctx, "rehearse-offsession", 15*time.Minute, "paper_selector_rehearsal_failed", toolContextHost, request.Release, request.NightInputDate)
	} else {
		raw, err = d.capability(ctx, "rehearse-selector", 25*time.Minute, "paper_selector_rehearsal_failed", contextContainer, toolContextHost, request.Release)
	}
	if err != nil {
		return err
	}
	if offsession {
		evidence, err := deploymentOffsessionEvidence(raw)
		if err != nil {
			return err
		}
		if recoveryString(evidence, "replay_anchor") != request.NightInputDate {
			return fail("paper_offsession_rehearsal_invalid")
		}
		d.emitEvidence("offsession_selector_replay", evidence)
	} else {
		active, err := deploymentActiveEvidence(raw)
		if err != nil {
			return err
		}
		regime, err := deploymentRegimeEvidence(raw)
		if err != nil {
			return err
		}
		d.emitEvidence("active_selector_rehearsal", active)
		d.emitEvidence("regime_shadow_rehearsal", regime)
	}
	if _, err = d.ops(ctx, nil, "release", "activate-experimental-paper", "--release-id", request.Release, "--entry", recoveryString(metadata, "entry_path"), "--task-context", contextContainer); err != nil {
		return err
	}
	if _, err = d.runtimeCall(ctx, "paper-day", "activate", "--task-context", contextContainer, "--install-context", "/var/lib/aiql/"+deploymentContexts[0]); err != nil {
		return err
	}
	if err = d.verifyPausedTerminal(ctx, metadata); err != nil {
		return err
	}
	if request.NightInputDate != "" {
		raw, err := d.capability(ctx, "rehearse-night", 10*time.Minute, "paper_night_rehearsal_failed", request.NightInputDate)
		if err != nil {
			return err
		}
		evidence, err := deploymentNightEvidence(raw)
		if err != nil {
			return err
		}
		if evidence["image_digest"] != metadata["image_digest"] || evidence["signal_date"] != request.NightInputDate {
			return fail("paper_night_rehearsal_binding_changed")
		}
		d.emitEvidence("night_input_rehearsal", evidence)
	}
	if err = d.requirePaused(ctx); err != nil {
		return err
	}
	if request.KeepPaused {
		return nil
	}
	if !request.Deadline.IsZero() && !d.recovery.now().Before(request.Deadline) {
		return fail("paper_upgrade_request_expired")
	}
	if recoveryExists(d.gate) {
		return unsafeDeployment("paper_recovery_required")
	}
	return d.resumeApproved(ctx)
}
func (d *Deployment) resumeApproved(ctx context.Context) error {
	owner, ok := d.cfg.Locks.(interface{ Owned(string) bool })
	if !ok || !owner.Owned(filepath.Join(d.cfg.StateDir, "control.lock")) {
		return fail("paper_adapter_lock_required")
	}
	binding, _, err := d.recovery.bindings(ctx)
	if err != nil {
		return err
	}
	body := recoveryObject{"portfolio_recovery_schema_version": 1, "mode": "resume", "issued_at": d.recovery.now().Format(time.RFC3339Nano), "expires_at": d.recovery.now().Add(5 * time.Minute).Format(time.RFC3339Nano)}
	for _, key := range repairBindingKeys {
		body[key] = binding[key]
	}
	d.recovery.approvedDeploymentResume = true
	d.recovery.beforeGateRemoval = d.recordResumeCommit
	d.recovery.abortGateRemoval = d.abortResumeCommit
	defer func() {
		d.recovery.approvedDeploymentResume = false
		d.recovery.beforeGateRemoval = nil
		d.recovery.abortGateRemoval = nil
	}()
	_, err = d.recovery.Execute(ctx, base64.RawURLEncoding.EncodeToString(recoveryCanonical(body)))
	return err
}
func (d *Deployment) emitEvidence(stage string, value recoveryObject) {
	if d.cfg.Emit == nil {
		return
	}
	defer func() { _ = recover() }()
	d.cfg.Emit(Event{Stage: stage, Status: "observed", At: d.recovery.now(), Details: map[string]any(value)})
}

// deploymentEvidence reads the capability's JSON result; with a key, the
// named sub-object of it. Anything else is missing evidence, never success.
func deploymentEvidence(raw []byte, key string) (recoveryObject, error) {
	value, err := recoveryJSON(lastObject(raw))
	if err != nil {
		return nil, fail("paper_rehearsal_evidence_invalid")
	}
	if key == "" {
		return value, nil
	}
	nested, ok := value[key].(map[string]any)
	if !ok || len(nested) == 0 {
		return nil, fail("paper_rehearsal_evidence_missing")
	}
	return recoveryObject(nested), nil
}
func deploymentZero(value any) bool { n, ok := recoveryInt(value); return ok && n == 0 }
func deploymentActiveEvidence(raw []byte) (recoveryObject, error) {
	v, err := deploymentEvidence(raw, "active_selector_rehearsal")
	if err != nil {
		return nil, err
	}
	selected := v["proposal_action"] == "select" && recoveryHas([]string{"cash", "enter"}, recoveryString(v, "decision_action")) && v["active_regime_verified"] == true && v["strategy_eligibility_verified"] == true && v["cash_path_verified"] == false
	cash := v["proposal_action"] == "cash" && v["decision_action"] == "cash" && v["active_regime_verified"] == false && v["strategy_eligibility_verified"] == false && v["cash_path_verified"] == true
	if v["status"] != "passed" || v["execution_scope"] != "isolated_active_selection_and_acceptance" || v["selector_version"] != "2.0.0" || v["regime_spec_version"] != "2.1.0" || (!selected && !cash) || !recoverySHA.MatchString(recoveryString(v, "proposal_sha256")) || v["broker_access"] != false || !deploymentZero(v["orders_submitted"]) || v["canonical_decision_changed"] != false || v["simulation"] != true || v["live_effect"] != "none" {
		return nil, fail("paper_active_rehearsal_invalid")
	}
	out := recoveryObject{"status": "active_selector_rehearsal_recorded"}
	for _, key := range []string{"selector_version", "regime_spec_version", "proposal_action", "active_regime_verified", "strategy_eligibility_verified", "cash_path_verified", "decision_action", "proposal_sha256", "broker_access", "orders_submitted", "canonical_decision_changed", "simulation", "live_effect"} {
		out[key] = v[key]
	}
	for _, key := range []string{"available_candidate_count", "data_unavailable_candidate_count", "failed_market_root_count"} {
		if value, exists := v[key]; exists {
			n, ok := recoveryInt(value)
			if !ok || n < 0 || n > 32 {
				return nil, fail("paper_active_rehearsal_invalid")
			}
			out[key] = n
		}
	}
	return out, nil
}
func deploymentOffsessionEvidence(raw []byte) (recoveryObject, error) {
	v, err := deploymentEvidence(raw, "")
	if err != nil {
		return nil, err
	}
	day, e1 := time.Parse(time.DateOnly, recoveryString(v, "trading_date"))
	anchor, e2 := time.Parse(time.DateOnly, recoveryString(v, "replay_anchor"))
	age, ok := recoveryInt(v["replay_age_days"])
	status, reason := recoveryString(v, "status"), recoveryString(v, "reason")
	passed := status == "passed" && reason == "" && v["selector_version"] == "2.0.0" && v["regime_binding_version"] == "2.1.0" && recoveryHas([]string{"cash", "enter"}, recoveryString(v, "decision_action")) && v["strategy_eligibility_verified"] == true && v["historical_regime_binding_verified"] == true && v["canonical_shadow_reused"] == false
	missing := status == "not_observed" && reason == "historical_control_incompatible"
	if e1 != nil || e2 != nil || !ok || age < 0 || age > 7 || anchor.Sub(day) != time.Duration(age)*24*time.Hour || (!passed && !missing) || v["execution_scope"] != "isolated_selection_and_acceptance" || !recoverySHA.MatchString(recoveryString(v, "proposal_sha256")) || v["broker_access"] != false || !deploymentZero(v["orders_submitted"]) || v["canonical_decision_changed"] != false || v["transaction_authority"] != false || v["simulation"] != true || v["live_effect"] != "none" {
		return nil, fail("paper_offsession_rehearsal_invalid")
	}
	result := recoveryObject{"status": "offsession_selector_replay_recorded", "reason": reason, "replay_date": day.Format(time.DateOnly), "replay_anchor": anchor.Format(time.DateOnly), "replay_age_days": age, "proposal_sha256": v["proposal_sha256"], "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
	if missing {
		result["status"] = "offsession_selector_replay_not_observed"
	} else {
		result["selector_version"] = "2.0.0"
		result["regime_binding_version"] = "2.1.0"
		result["decision_action"] = v["decision_action"]
	}
	return result, nil
}
func deploymentNightEvidence(raw []byte) (recoveryObject, error) {
	var selected recoveryObject
	for _, line := range strings.Split(string(raw), "\n") {
		v, err := recoveryJSON([]byte(line))
		if err != nil || v["status"] != "night_input_rehearsal_passed" {
			continue
		}
		if selected != nil {
			return nil, fail("paper_night_rehearsal_invalid")
		}
		if !recoveryImage.MatchString(recoveryString(v, "image_digest")) || !recoveryDate.MatchString(recoveryString(v, "trading_date")) || !recoveryDate.MatchString(recoveryString(v, "signal_date")) || v["strategy_id"] != "tmf-day-price-shock-night-reversal" || v["strategy_version"] != "0.2.0" || !recoveryHas([]string{"flat", "long", "short"}, recoveryString(v, "signal")) || !recoveryHas([]string{"current", "historical-rehearsal"}, recoveryString(v, "evidence_mode")) || !recoveryHas([]string{"Bull", "Bear", "Sideway", "uncertain"}, recoveryString(v, "regime_direction")) || !deploymentZero(v["orders_submitted"]) || v["canonical_decision_changed"] != false || v["simulation"] != true || v["live_effect"] != "none" {
			return nil, fail("paper_night_rehearsal_invalid")
		}
		selected = recoveryObject{"status": "night_input_rehearsal_recorded"}
		for _, key := range []string{"image_digest", "trading_date", "signal_date", "evidence_mode", "strategy_id", "strategy_version", "signal", "regime_direction", "orders_submitted", "canonical_decision_changed", "simulation", "live_effect"} {
			selected[key] = v[key]
		}
	}
	if selected == nil {
		return nil, fail("paper_night_rehearsal_missing")
	}
	return selected, nil
}
func deploymentRegimeEvidence(raw []byte) (recoveryObject, error) {
	envelope, err := deploymentEvidence(raw, "regime_shadow_rehearsal")
	if err != nil {
		return nil, err
	}
	v := recoveryMap(envelope["observation"])
	status := recoveryString(v, "status")
	schema, ok := recoveryInt(v["regime_shadow_observation_schema_version"])
	day, e1 := time.Parse(time.DateOnly, recoveryString(v, "trading_date"))
	active, activeOK := v["active_regime_observed"].(bool)
	if !ok || schema != 1 || !recoveryHas([]string{"observed", "not_observed"}, status) || envelope["status"] != status || envelope["transaction_authority"] != false || envelope["live_effect"] != "none" || v["selector_effect"] != "none" || v["paper_effect"] != "none" || v["live_effect"] != "none" || v["source_product"] != "TX" || !activeOK || e1 != nil {
		return nil, fail("paper_regime_rehearsal_invalid")
	}
	direction, volatility := recoveryString(v, "direction"), recoveryString(v, "volatility")
	directions := []string{"Bull", "Bear", "Sideway"}
	vols := []string{"Low", "Normal", "High"}
	for _, key := range []string{"spec_id", "spec_version", "spec_sha256"} {
		if _, ok := v[key].(string); !ok {
			return nil, fail("paper_regime_rehearsal_invalid")
		}
	}
	for _, key := range []string{"direction", "volatility", "evidence_sha256", "source_as_of", "active_direction", "active_volatility", "reason"} {
		if value, exists := v[key]; exists {
			if _, ok := value.(string); !ok {
				return nil, fail("paper_regime_rehearsal_invalid")
			}
		}
	}
	if !recoveryHas([]string{"", "tmf-daily-tx-source-two-dimensional"}, recoveryString(v, "spec_id")) || !recoveryHas([]string{"", "2.1.0"}, recoveryString(v, "spec_version")) {
		return nil, fail("paper_regime_rehearsal_invalid")
	}
	for _, key := range []string{"spec_sha256", "evidence_sha256"} {
		value := recoveryString(v, key)
		if value != "" && !recoverySHA.MatchString(value) {
			return nil, fail("paper_regime_rehearsal_invalid")
		}
	}
	if direction != "" && !recoveryHas(directions, direction) || volatility != "" && !recoveryHas(vols, volatility) {
		return nil, fail("paper_regime_rehearsal_invalid")
	}
	if active {
		ad, av := recoveryString(v, "active_direction"), recoveryString(v, "active_volatility")
		dm, dok := v["direction_match"].(bool)
		vm, vok := v["volatility_match"].(bool)
		if !recoveryHas(directions, ad) || !recoveryHas(vols, av) || !dok || !vok || dm != (ad == direction) || vm != (av == volatility) {
			return nil, fail("paper_regime_rehearsal_invalid")
		}
	} else if recoveryString(v, "active_direction") != "" || recoveryString(v, "active_volatility") != "" || v["direction_match"] != nil || v["volatility_match"] != nil {
		return nil, fail("paper_regime_rehearsal_invalid")
	}
	source := recoveryString(v, "source_as_of")
	if source != "" {
		at, err := time.Parse(time.DateOnly, source)
		if err != nil || !at.Before(day) {
			return nil, fail("paper_regime_rehearsal_invalid")
		}
	}
	if status == "observed" {
		if recoveryString(v, "reason") != "" || source == "" || v["spec_id"] != "tmf-daily-tx-source-two-dimensional" || v["spec_version"] != "2.1.0" || v["spec_sha256"] != "4ec3edd75f651af90de90c9ba859f20ff8a0a790346be84312e8b14456c78efa" || !recoveryHas(directions, direction) || !recoveryHas(vols, volatility) || !recoverySHA.MatchString(recoveryString(v, "evidence_sha256")) {
			return nil, fail("paper_regime_rehearsal_invalid")
		}
	} else {
		reasons := strings.Fields("shadow_configuration_invalid shadow_evidence_digest_failed shadow_indicators_invalid shadow_indicators_unavailable shadow_market_evidence_incomplete shadow_market_tool_unavailable shadow_source_date_invalid shadow_spec_drift shadow_spec_invalid shadow_spec_unavailable shadow_summary_invalid shadow_summary_unavailable shadow_trading_date_invalid")
		if !recoveryHas(reasons, recoveryString(v, "reason")) {
			return nil, fail("paper_regime_rehearsal_invalid")
		}
	}
	safe := recoveryObject{}
	for _, key := range []string{"regime_shadow_observation_schema_version", "status", "reason", "trading_date", "source_product", "source_as_of", "spec_id", "spec_version", "spec_sha256", "direction", "volatility", "evidence_sha256", "active_regime_observed", "active_direction", "active_volatility", "direction_match", "volatility_match", "selector_effect", "paper_effect", "live_effect"} {
		if value, exists := v[key]; exists {
			safe[key] = value
		}
	}
	return recoveryObject{"status": "regime_shadow_rehearsal_recorded", "observation": safe, "transaction_authority": false, "live_effect": "none"}, nil
}

// capability runs one Go-owned Host capability for the deployment, under the
// same terms as the retired adapter calls: a bound that ran out, or a container
// command that ended without a result, leaves the generation unknown (its work
// may still be running in the container); every other failure is the given
// known code.
func (d *Deployment) capability(ctx context.Context, name string, timeout time.Duration, code string, args ...string) ([]byte, error) {
	controller, err := NewController(d.cfg)
	if err != nil {
		return nil, err
	}
	result, err := controller.capability(ctx, name, timeout, args...)
	if ctx.Err() != nil || controller.commandLost {
		return nil, unsafeDeployment("paper_release_terminal_unknown")
	}
	if err != nil {
		return nil, fail(code)
	}
	return result.Stdout, nil
}
