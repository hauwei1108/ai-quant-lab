package papercontrol

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// legacyGateEarliest and legacyGateCutoff bound the single-use 2026-10-19
// legacy Gate recovery (decision workspace/decisions/2026-10-19-go-paper-no-context-gate-recovery.md).
// Only a Gate the retired Bash host wrote that day, before the first Go
// host-control install, qualifies. Delete this mode after use.
var (
	legacyGateEarliest = time.Date(2026, 10, 19, 0, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*3600))
	legacyGateCutoff   = time.Date(2026, 10, 19, 15, 58, 0, 0, time.FixedZone("Asia/Taipei", 8*3600))
)

// executeWithoutContext verifies, and on complete removes, only the empty
// legacy Gate the retired Bash failure-safety left after deleting the
// Portfolio Context. It never enables a timer, writes or restores a Context,
// touches Broker or market context files, submits or cancels an order, or
// touches Live. Every refusal leaves the Gate and all state untouched.
func (r *Recovery) executeWithoutContext(ctx context.Context, mode, encoded string) (RecoveryResult, error) {
	if r.approvedDeploymentResume || r.completingRecovery {
		return nil, fail("recovery_mode_invalid")
	}
	body, want, err := r.noContextRequest(encoded, mode)
	if err != nil {
		return nil, err
	}
	result, err := r.noContextLocked(ctx, mode, body, want)
	if err != nil || mode != "complete-no-context" {
		return result, err
	}
	// The Gate is already gone. A watchdog failure is reported beside that
	// fact and never turned into an error that would hide gate_removed.
	result["watchdog_started"] = true
	if _, err = r.command(ctx, []string{"systemctl", "start", "aiql-watchdog.timer"}, "watchdog_restore_failed", 3*time.Second); err != nil {
		code := "watchdog_restore_failed"
		var failure *Failure
		if errors.As(err, &failure) {
			code = failure.Code
		}
		result["watchdog_started"] = false
		result["watchdog_error"] = code
	}
	return result, nil
}

func (r *Recovery) noContextLocked(ctx context.Context, mode string, body recoveryObject, want *recoveryGateStamp) (RecoveryResult, error) {
	complete := mode == "complete-no-context"
	control, err := r.lock(ctx, "control.lock")
	if err != nil {
		return nil, err
	}
	defer control()
	runtime, err := r.lock(ctx, "portfolio-runtime.lock")
	if err != nil {
		return nil, err
	}
	defer runtime()
	// verify only observes, so a stale Broker/market context left by the
	// interrupted session is reported instead of hiding the account state.
	stale, err := r.noContextQuiet(!complete)
	if err != nil {
		return nil, err
	}
	stamp, err := r.legacyGate(want)
	if err != nil {
		return nil, err
	}
	image, err := r.noContextImage(body)
	if err != nil {
		return nil, err
	}
	if err = r.runtimeIsolation(ctx, image); err != nil {
		return nil, err
	}
	generation, err := r.currentContainerID(ctx)
	if err != nil {
		return nil, err
	}
	release, program := recoveryString(body, "release_id"), recoveryString(body, "program_sha256")
	r.program = "/opt/aiql/workspace/automation/runtime-control/contexts/" + release + "-portfolio-program.json"
	if hash, e := recoveryDigest(r.containerPath(r.program)); e != nil || hash != program {
		return nil, fail("portfolio_program_invalid")
	}
	binding, err := r.noContextCandidate(release, program)
	if err != nil {
		return nil, err
	}
	if err = r.paused(ctx); err != nil {
		return nil, err
	}
	services, err := r.serviceState(ctx, false)
	if err != nil {
		return nil, err
	}
	status, err := r.runtimeCode(ctx, "status", "portfolio_program_invalid")
	if err != nil {
		return nil, err
	}
	if status["status"] != "observed" || status["release_id"] != release || status["program_sha256"] != program || status["simulation"] != true || status["live_effect"] != "none" {
		return nil, fail("portfolio_program_invalid")
	}
	first, err := r.snapshot(ctx)
	if err != nil {
		return nil, err
	}
	if first["safe_for_resume"] != true || recoveryFlat(status) != nil {
		if !complete {
			return noContextNotFlat(first, status, stale), nil
		}
		if first["safe_for_resume"] != true {
			return nil, fail("broker_not_flat_or_orders_unknown")
		}
		return nil, recoveryFlat(status)
	}
	session := "day"
	if r.now().Hour() >= 15 || r.now().Hour() < 5 {
		session = "night"
	}
	date, err := r.exchangeDate(ctx, session)
	if err != nil {
		return nil, err
	}
	tradingDate := r.now().Format(time.DateOnly)
	if date["status"] == "resolved" {
		tradingDate = recoveryString(date, "trading_date")
	}
	reconciled, err := r.runtimeCode(ctx, "reconcile", "canonical_reconcile_failed", "--trading-date", tradingDate)
	if err != nil {
		return nil, err
	}
	if reconciled["status"] != "reconciled" || reconciled["simulation"] != true || reconciled["live_effect"] != "none" || reconciled["release_id"] != release || reconciled["program_sha256"] != program {
		return nil, fail("canonical_reconcile_failed")
	}
	if err = recoveryFlat(reconciled); err != nil {
		return nil, err
	}
	second, err := r.snapshot(ctx)
	if err != nil {
		return nil, err
	}
	if second["safe_for_resume"] != true {
		return nil, fail("broker_not_flat_or_orders_unknown")
	}
	if err = r.paused(ctx); err != nil {
		return nil, err
	}
	if err = r.unchangedServices(ctx, services, false); err != nil {
		return nil, err
	}
	unlock, err := r.lock(ctx, "agent-paper-safety.lock")
	if err != nil {
		return nil, err
	}
	defer unlock()
	if !r.noContextWindow(body) {
		return nil, fail("portfolio_recovery_request_invalid")
	}
	if err = r.sameLegacyGate(stamp, want); err != nil {
		return nil, err
	}
	if current, err := r.noContextQuiet(!complete); err != nil {
		return nil, err
	} else if current != stale {
		return nil, fail("paper_stale_context_changed")
	}
	if hash, e := recoveryDigest(r.containerPath(r.program)); e != nil || hash != program {
		return nil, fail("portfolio_binding_changed")
	}
	if raw, e := recoveryRead(filepath.Join(r.cfg.Root, "deployments/paper.current"), 4096); e != nil || strings.TrimSpace(string(raw)) != image {
		return nil, fail("portfolio_binding_changed")
	}
	live, err := r.command(ctx, []string{"docker", "inspect", "--format", "{{.State.Status}}", "aiql-live"}, "recovery_command_failed", 2*time.Second)
	if err != nil {
		return nil, err
	}
	if !recoveryHas([]string{"created", "exited"}, string(live)) {
		return nil, fail("live_not_stopped")
	}
	current, err := r.currentContainerID(ctx)
	if err != nil {
		return nil, err
	}
	if current != generation {
		return nil, fail("runtime_generation_changed")
	}
	if err = r.paused(ctx); err != nil {
		return nil, err
	}
	if err = r.unchangedServices(ctx, services, false); err != nil {
		return nil, err
	}
	if err = recoveryFresh(second, r.now()); err != nil {
		return nil, err
	}
	result := RecoveryResult{"release_id": release, "program_sha256": program, "image_digest": image, "candidate_binding": binding, "orders_verified": second["orders_verified"], "as_of": second["as_of"], "pending_order": reconciled["pending_order"], "day_lane_flat": reconciled["day_lane_flat"], "multi_day_held": reconciled["multi_day_held"], "reconciled": true, "stale_broker_context_present": stale, "timers_enabled_active": false, "orders_submitted": 0, "transaction_authority": false, "simulation": true, "production_accessed": false, "live_effect": "none"}
	for _, key := range snapshotCountKeys {
		result[key] = second[key]
	}
	if !complete {
		result["status"] = "verified_no_context_gate_retained"
		result["gate_present"] = true
		result["gate"] = recoveryObject{"mtime_ns": stamp.ModNS, "size": stamp.Size, "sha256": stamp.SHA, "identity": stamp.Identity}
		result["gate_mtime"] = time.Unix(0, stamp.ModNS).In(legacyGateCutoff.Location()).Format(time.RFC3339Nano)
		return result, nil
	}
	// Prove the exact Gate once more immediately before removing it.
	if err = r.sameLegacyGate(stamp, want); err != nil {
		return nil, err
	}
	if err = os.Remove(r.gate); err != nil {
		return nil, fail("safety_gate_remove_failed")
	}
	result["status"] = "recovery_completed_paused_no_context"
	result["gate_present"] = false
	result["gate_removed"] = true
	return result, nil
}

// noContextRequest accepts exactly the keys of one mode. complete also binds
// the Gate stamp the Owner copied from the verify result.
func (r *Recovery) noContextRequest(encoded, mode string) (recoveryObject, *recoveryGateStamp, error) {
	body, err := recoveryDecode(encoded)
	if err != nil {
		return nil, nil, fail("portfolio_recovery_request_invalid")
	}
	keys := []string{"portfolio_recovery_schema_version", "mode", "release_id", "program_sha256", "image_digest", "issued_at", "expires_at"}
	if mode == "complete-no-context" {
		keys = append(keys, "gate")
	}
	if len(body) != len(keys) {
		return nil, nil, fail("portfolio_recovery_request_invalid")
	}
	for _, key := range keys {
		if _, ok := body[key]; !ok {
			return nil, nil, fail("portfolio_recovery_request_invalid")
		}
	}
	v, ok := recoveryInt(body["portfolio_recovery_schema_version"])
	release := recoveryString(body, "release_id")
	// repairIdent also refuses "." and "..", which would escape daily-candidates.
	if !ok || v != 1 || body["mode"] != mode || !recoveryID.MatchString(release) || !repairIdent.MatchString(release) || !recoverySHA.MatchString(recoveryString(body, "program_sha256")) || !recoveryImage.MatchString(recoveryString(body, "image_digest")) || !r.noContextWindow(body) {
		return nil, nil, fail("portfolio_recovery_request_invalid")
	}
	if mode != "complete-no-context" {
		return body, nil, nil
	}
	gate, ok := body["gate"].(map[string]any)
	if !ok || len(gate) != 4 {
		return nil, nil, fail("portfolio_recovery_request_invalid")
	}
	modified, okModified := recoveryInt(gate["mtime_ns"])
	size, okSize := recoveryInt(gate["size"])
	sha, _ := gate["sha256"].(string)
	identity, _ := gate["identity"].(string)
	if !okModified || !okSize || !recoverySHA.MatchString(sha) || !recoverySHA.MatchString(identity) {
		return nil, nil, fail("portfolio_recovery_request_invalid")
	}
	return body, &recoveryGateStamp{ModNS: modified, Size: size, SHA: sha, Identity: identity}, nil
}
func (r *Recovery) noContextWindow(body recoveryObject) bool {
	issued, e1 := time.Parse(time.RFC3339Nano, recoveryString(body, "issued_at"))
	expiry, e2 := time.Parse(time.RFC3339Nano, recoveryString(body, "expires_at"))
	now := r.now()
	return e1 == nil && e2 == nil && !now.Before(issued) && now.Before(expiry) && expiry.Sub(issued) > 0 && expiry.Sub(issued) <= 10*time.Minute
}

// noContextQuiet proves no other control operation or Context exists, and
// reports a stale Broker/market context, which only allowStale tolerates. An
// empty file counts as present.
func (r *Recovery) noContextQuiet(allowStale bool) (bool, error) {
	for _, name := range []string{"paper-switch.pending.json", "portfolio-repair.pending.json", "host-control-install.pending.json"} {
		if recoveryExists(filepath.Join(r.host, name)) {
			return false, fail("paper_other_operation_pending")
		}
	}
	if recoveryExists(filepath.Join(r.host, "runtime-command.pending.json")) {
		return false, fail("runtime_terminal_unknown")
	}
	entries, err := os.ReadDir(r.host)
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		return false, fail("paper_other_operation_pending")
	}
	for _, entry := range entries {
		// createGate stages portfolio-resume-<nonce>.pending before linking it.
		if strings.HasPrefix(entry.Name(), "portfolio-resume-") && strings.Contains(entry.Name(), ".pending") {
			return false, fail("paper_other_operation_pending")
		}
	}
	runtime := filepath.Join(r.paper, "runtime")
	for _, name := range []string{"agent-paper-control-context.pending.json", "qualified-single-day-paper-trial-control-context.pending.json"} {
		if recoveryExists(filepath.Join(runtime, name)) {
			return false, fail("paper_control_context_busy")
		}
	}
	if recoveryExists(filepath.Join(runtime, "selector.pending.json")) {
		return false, fail("paper_other_operation_pending")
	}
	// Same mirror directory NewDeployment uses.
	mirror := r.cfg.Configuration["runtime_state_dir"]
	if mirror == "" {
		mirror = "/var/lib/aiql"
	}
	for _, name := range deploymentContexts {
		for _, dir := range []string{runtime, mirror} {
			if recoveryExists(filepath.Join(dir, name)) {
				return false, fail("portfolio_context_present")
			}
		}
	}
	// Any other in-progress marker, including those the retired Bash host
	// removed only from a trap (an interrupted run leaves them behind), means
	// an operation never finished.
	for _, dir := range []string{r.host, runtime, mirror, filepath.Join(r.paper, "workspace/automation")} {
		entries, err := os.ReadDir(dir)
		if err != nil && !errors.Is(err, os.ErrNotExist) {
			return false, fail("paper_other_operation_pending")
		}
		for _, entry := range entries {
			if strings.Contains(entry.Name(), ".pending") {
				return false, fail("paper_unknown_pending_marker")
			}
		}
	}
	stale := recoveryExists(r.brokerContext) || recoveryExists(filepath.Join(r.paper, "workspace/automation/agent-paper-market-context.json"))
	if stale && !allowStale {
		return true, fail("paper_stale_context_present")
	}
	return stale, nil
}

// legacyGate accepts only an empty Gate older than the single-use cutoff and,
// for complete, the exact Gate the verify result reported.
func (r *Recovery) legacyGate(want *recoveryGateStamp) (*recoveryGateStamp, error) {
	stamp, err := r.gateObservation()
	if err != nil {
		return nil, err
	}
	if stamp == nil {
		return nil, fail("recovery_gate_missing")
	}
	if stamp.Size != 0 {
		return nil, fail("recovery_gate_not_empty")
	}
	if modified := time.Unix(0, stamp.ModNS); modified.Before(legacyGateEarliest) || !modified.Before(legacyGateCutoff) {
		return nil, fail("recovery_gate_not_legacy")
	}
	if want != nil && !recoveryGateEqual(want, stamp) {
		return nil, fail("safety_gate_changed")
	}
	return stamp, nil
}
func (r *Recovery) sameLegacyGate(stamp, want *recoveryGateStamp) error {
	current, err := r.gateObservation()
	if err != nil {
		return err
	}
	if current == nil || !recoveryGateEqual(stamp, current) || want != nil && !recoveryGateEqual(want, current) {
		return fail("safety_gate_changed")
	}
	return nil
}
func (r *Recovery) noContextImage(body recoveryObject) (string, error) {
	raw, err := recoveryRead(filepath.Join(r.cfg.Root, "deployments/paper.current"), 4096)
	image := strings.TrimSpace(string(raw))
	if err != nil || !recoveryImage.MatchString(image) || image != recoveryString(body, "image_digest") {
		return "", fail("portfolio_image_invalid")
	}
	return image, nil
}

// noContextCandidate binds the program to a prepared daily candidate when
// one exists for the release.
func (r *Recovery) noContextCandidate(release, program string) (string, error) {
	path := filepath.Join(r.cfg.Root, "daily-candidates", release, "prepared.json")
	if !recoveryExists(path) {
		return "absent", nil
	}
	raw, err := deploymentRead(path, 4*1024*1024)
	if err != nil {
		return "", fail("portfolio_program_unbound")
	}
	metadata, err := recoveryJSON(raw)
	if err != nil || recoveryString(recoveryMap(metadata["portfolio_program_reference"]), "sha256") != program {
		return "", fail("portfolio_program_unbound")
	}
	return "matched", nil
}
func noContextNotFlat(snapshot, status recoveryObject, stale bool) RecoveryResult {
	result := RecoveryResult{"status": "not_flat_gate_retained", "gate_present": true, "stale_broker_context_present": stale, "orders_verified": snapshot["orders_verified"], "as_of": snapshot["as_of"], "position_observation": snapshot["position_observation"], "pending_order": status["pending_order"], "day_lane_flat": status["day_lane_flat"], "multi_day_held": status["multi_day_held"], "timers_enabled_active": false, "orders_submitted": 0, "transaction_authority": false, "simulation": true, "live_effect": "none"}
	for _, key := range snapshotCountKeys {
		result[key] = snapshot[key]
	}
	return result
}
