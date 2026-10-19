package papercontrol

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/base64"
	"errors"
	"net/url"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"strings"
	"time"

	_ "modernc.org/sqlite"
)

const repairReview = "aiql-daily-review.timer"

var repairReferencePattern = regexp.MustCompile(`^workspace/automation/runtime-control/(contexts|rosters|releases|experimental-paper-entries)/[A-Za-z0-9._-]+\.(json|yaml)$`)
var repairIdent = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`)
var repairBindingKeys = []string{"release_id", "context_sha256", "program_sha256", "image_digest"}

type repairCandidate struct {
	metadata               recoveryObject
	metadataSHA, directory string
	contextRaw             []byte
	programSHA             string
}

func repairRead(path string) ([]byte, error) {
	raw, err := recoveryRead(path, 4*1024*1024)
	if err != nil {
		return nil, fail("repair_file_invalid")
	}
	return raw, nil
}
func repairObject(path string) (recoveryObject, error) {
	raw, err := repairRead(path)
	if err != nil {
		return nil, err
	}
	o, err := recoveryJSON(raw)
	if err != nil {
		return nil, fail("repair_evidence_invalid")
	}
	return o, nil
}
func repairWrite(path string, raw []byte) error {
	// New workspace directories must stay traversable by container uid 10001,
	// matching the retired Python writer; the file itself remains 0600.
	if err := os.MkdirAll(filepath.Dir(path), 0755); err != nil {
		return fail("repair_file_invalid")
	}
	if info, e := os.Lstat(path); e == nil && info.Mode()&os.ModeSymlink != 0 {
		return fail("repair_file_invalid")
	}
	nonce := recoveryNonce()
	if nonce == "" {
		return fail("repair_file_invalid")
	}
	temp := path + "." + nonce + ".pending"
	defer os.Remove(temp)
	f, err := os.OpenFile(temp, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if err != nil {
		return fail("repair_file_invalid")
	}
	_, err = f.Write(raw)
	if err == nil {
		err = f.Sync()
	}
	closeErr := f.Close()
	if err == nil {
		err = closeErr
	}
	if err == nil {
		err = os.Rename(temp, path)
	}
	if err != nil {
		return fail("repair_file_invalid")
	}
	return nil
}
func repairWithout(o recoveryObject, keys ...string) recoveryObject {
	out := recoveryObject{}
	for k, v := range o {
		if !recoveryHas(keys, k) {
			out[k] = v
		}
	}
	return out
}
func (r *Recovery) repairRequest(encoded string) (recoveryObject, error) {
	body, err := recoveryDecode(encoded)
	if err != nil {
		return nil, fail("repair_request_invalid")
	}
	keys := []string{"portfolio_recovery_schema_version", "mode", "release_id", "context_sha256", "program_sha256", "image_digest", "target_release_id", "target_image_digest", "client_order_id", "issued_at", "expires_at"}
	if len(body) != len(keys) {
		return nil, fail("repair_request_invalid")
	}
	for _, k := range keys {
		if _, ok := body[k]; !ok {
			return nil, fail("repair_request_invalid")
		}
	}
	schema, ok := recoveryInt(body["portfolio_recovery_schema_version"])
	if !ok || schema != 1 || !recoveryHas([]string{"repair", "recover-repair"}, recoveryString(body, "mode")) {
		return nil, fail("repair_request_invalid")
	}
	issued, e1 := time.Parse(time.RFC3339Nano, recoveryString(body, "issued_at"))
	expiry, e2 := time.Parse(time.RFC3339Nano, recoveryString(body, "expires_at"))
	if e1 != nil || e2 != nil {
		return nil, fail("repair_request_invalid")
	}
	now := r.now()
	if now.Before(issued) || !now.Before(expiry) || expiry.Sub(issued) <= 0 || expiry.Sub(issued) > 10*time.Minute {
		return nil, fail("repair_request_expired")
	}
	if !repairIdent.MatchString(recoveryString(body, "release_id")) || !repairIdent.MatchString(recoveryString(body, "target_release_id")) || body["release_id"] == body["target_release_id"] || !recoverySHA.MatchString(recoveryString(body, "context_sha256")) || !recoverySHA.MatchString(recoveryString(body, "program_sha256")) || !recoveryImage.MatchString(recoveryString(body, "image_digest")) || !recoveryImage.MatchString(recoveryString(body, "target_image_digest")) || body["image_digest"] == body["target_image_digest"] {
		return nil, fail("repair_request_invalid")
	}
	if strings.Split(recoveryString(body, "image_digest"), "@")[0] != strings.Split(recoveryString(body, "target_image_digest"), "@")[0] {
		return nil, fail("repair_image_repository_changed")
	}
	id := recoveryString(body, "client_order_id")
	if body["mode"] == "repair" && id != "agent-paper-"+now.Format("20060102")+"-day-entry" {
		return nil, fail("repair_order_scope_invalid")
	}
	if body["mode"] == "recover-repair" {
		if len(id) != len("agent-paper-20261001-day-entry") || !strings.HasPrefix(id, "agent-paper-") || !strings.HasSuffix(id, "-day-entry") {
			return nil, fail("repair_order_scope_invalid")
		}
		day, err := time.ParseInLocation("20060102", id[12:20], now.Location())
		if err != nil || day.After(now) {
			return nil, fail("repair_order_scope_invalid")
		}
	}
	return body, nil
}
func repairReference(root string, value any, candidate bool) (recoveryObject, []byte, error) {
	ref := recoveryMap(value)
	path, sha := recoveryString(ref, "path"), recoveryString(ref, "sha256")
	if !repairReferencePattern.MatchString(path) || !recoverySHA.MatchString(sha) {
		return nil, nil, fail("repair_reference_invalid")
	}
	relative := path
	if candidate {
		relative = "runtime-control/" + strings.TrimPrefix(path, "workspace/automation/runtime-control/")
	}
	target := filepath.Join(root, filepath.FromSlash(relative))
	for parent := filepath.Dir(target); parent != root; parent = filepath.Dir(parent) {
		rel, err := filepath.Rel(root, parent)
		if err != nil || strings.HasPrefix(rel, "..") {
			return nil, nil, fail("repair_reference_invalid")
		}
		info, err := os.Lstat(parent)
		if err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 {
			return nil, nil, fail("repair_reference_invalid")
		}
	}
	raw, err := repairRead(target)
	if err != nil {
		return nil, nil, err
	}
	if recoveryHash(raw) != sha {
		return nil, nil, fail("repair_reference_changed")
	}
	o, err := recoveryJSON(raw)
	if err != nil {
		return nil, nil, fail("repair_evidence_invalid")
	}
	return o, raw, nil
}
func (r *Recovery) repairPlan(body recoveryObject, sourceContextRaw []byte) (repairCandidate, error) {
	var result repairCandidate
	directory := filepath.Join(r.cfg.Root, "daily-candidates", recoveryString(body, "target_release_id"))
	info, err := os.Lstat(directory)
	if err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 {
		return result, fail("repair_candidate_invalid")
	}
	raw, err := repairRead(filepath.Join(directory, "prepared.json"))
	if err != nil {
		return result, err
	}
	meta, err := recoveryJSON(raw)
	if err != nil {
		return result, fail("repair_evidence_invalid")
	}
	schema, ok := recoveryInt(meta["portfolio_candidate_schema_version"])
	if !ok || schema != 2 || meta["release_id"] != body["target_release_id"] || meta["image_digest"] != body["target_image_digest"] {
		return result, fail("repair_candidate_binding_invalid")
	}
	artifacts, ok := meta["artifacts"].([]any)
	if !ok || len(artifacts) < 1 || len(artifacts) > 32 {
		return result, fail("repair_artifacts_invalid")
	}
	byPath := map[string]any{}
	for _, ref := range artifacts {
		path := recoveryString(recoveryMap(ref), "path")
		if _, exists := byPath[path]; exists {
			return result, fail("repair_artifacts_invalid")
		}
		if _, _, err = repairReference(directory, ref, true); err != nil {
			return result, err
		}
		byPath[path] = ref
	}
	entryRef, eok := byPath[recoveryString(meta, "entry_path")]
	_, mok := byPath[recoveryString(meta, "manifest_path")]
	if !eok || !mok {
		return result, fail("repair_artifacts_invalid")
	}
	entry, _, err := repairReference(directory, entryRef, true)
	if err != nil {
		return result, err
	}
	if sourceContextRaw == nil {
		sourceContextRaw, err = repairRead(r.contextPath)
		if err != nil {
			return result, err
		}
	}
	sourceContext, err := recoveryJSON(sourceContextRaw)
	if err != nil {
		return result, fail("repair_evidence_invalid")
	}
	sourceProgram, err := repairObject(filepath.Join(r.paper, "workspace/automation/runtime-control/contexts", recoveryString(body, "release_id")+"-portfolio-program.json"))
	if err != nil {
		return result, err
	}
	contextValue, contextRaw, err := repairReference(directory, meta["context_reference"], true)
	if err != nil {
		return result, err
	}
	program, _, err := repairReference(directory, meta["portfolio_program_reference"], true)
	if err != nil {
		return result, err
	}
	if !recoveryEqual(program, meta["portfolio_program"]) {
		return result, fail("repair_candidate_binding_invalid")
	}
	if !recoveryEqual(repairWithout(contextValue, "operational_release_id", "exact_image_digest", "roster_reference"), repairWithout(sourceContext, "operational_release_id", "exact_image_digest", "roster_reference")) {
		return result, fail("repair_daily_scope_changed")
	}
	if !recoveryEqual(repairWithout(program, "operational_release_id", "exact_image_digest", "strategy_contexts"), repairWithout(sourceProgram, "operational_release_id", "exact_image_digest", "strategy_contexts")) {
		return result, fail("repair_program_scope_changed")
	}
	if contextValue["operational_release_id"] != body["target_release_id"] || program["operational_release_id"] != body["target_release_id"] || contextValue["exact_image_digest"] != body["target_image_digest"] || program["exact_image_digest"] != body["target_image_digest"] {
		return result, fail("repair_candidate_binding_invalid")
	}
	oldStrategies, err := repairStrategies(r.paper, sourceProgram, false)
	if err != nil {
		return result, err
	}
	newStrategies, err := repairStrategies(directory, program, true)
	if err != nil {
		return result, err
	}
	if !recoveryEqual(oldStrategies, newStrategies) {
		return result, fail("repair_strategy_scope_changed")
	}
	oldRoster, _, err := repairReference(r.paper, sourceContext["roster_reference"], false)
	if err != nil {
		return result, err
	}
	newRoster, _, err := repairReference(directory, contextValue["roster_reference"], true)
	if err != nil {
		return result, err
	}
	if !recoveryEqual(oldRoster, newRoster) {
		return result, fail("repair_roster_scope_changed")
	}
	oldEntry, err := repairObject(filepath.Join(r.paper, "workspace/automation/runtime-control/experimental-paper-entries", recoveryString(body, "release_id")+".json"))
	if err != nil {
		return result, err
	}
	if entry["authority"] == nil || !recoveryEqual(entry["authority"], oldEntry["authority"]) {
		return result, fail("repair_authority_changed")
	}
	selector, err := repairRead(filepath.Join(r.cfg.Root, "paper-selector/current.json"))
	if err != nil {
		return result, err
	}
	if recoveryMap(meta["selector"])["sha256"] != recoveryHash(selector) {
		return result, fail("repair_selector_changed")
	}
	for _, k := range []string{"context_reference", "portfolio_program_reference"} {
		ref := recoveryMap(meta[k])
		if !recoveryEqual(byPath[recoveryString(ref, "path")], ref) {
			return result, fail("repair_artifacts_invalid")
		}
	}
	return repairCandidate{metadata: meta, metadataSHA: recoveryHash(raw), directory: directory, contextRaw: contextRaw, programSHA: recoveryString(recoveryMap(meta["portfolio_program_reference"]), "sha256")}, nil
}
func repairStrategies(root string, program recoveryObject, candidate bool) (recoveryObject, error) {
	refs, ok := program["strategy_contexts"].([]any)
	if !ok {
		return nil, fail("repair_strategy_scope_changed")
	}
	out := recoveryObject{}
	for _, ref := range refs {
		row, _, err := repairReference(root, ref, candidate)
		if err != nil {
			return nil, err
		}
		key := recoveryString(row, "strategy_id") + "@" + recoveryString(row, "strategy_version")
		if _, exists := out[key]; exists {
			return nil, fail("repair_strategy_scope_changed")
		}
		out[key] = repairWithout(row, "operational_release_id")
	}
	return out, nil
}
func (r *Recovery) repairLedger(ctx context.Context) (recoveryObject, error) {
	path := filepath.Join(r.paper, "runtime/runtime.sqlite3")
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() {
		return nil, fail("repair_ledger_invalid")
	}
	absolute, err := filepath.Abs(path)
	if err != nil {
		return nil, fail("repair_ledger_invalid")
	}
	u := url.URL{Scheme: "file", Path: filepath.ToSlash(absolute), RawQuery: "mode=ro&_pragma=busy_timeout(2000)", OmitHost: true}
	db, err := sql.Open("sqlite", u.String())
	if err != nil {
		return nil, fail("repair_ledger_invalid")
	}
	defer db.Close()
	var raw string
	err = db.QueryRowContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type='paper.portfolio_ledger' AND schedule_id='tmf-paper-portfolio' ORDER BY event_sequence DESC LIMIT 1").Scan(&raw)
	if err != nil || len(raw) > 256*1024 {
		return nil, fail("repair_ledger_invalid")
	}
	o, err := recoveryJSON([]byte(raw))
	if err != nil {
		return nil, fail("repair_ledger_invalid")
	}
	schema, ok := recoveryInt(o["portfolio_ledger_schema_version"])
	ledger := recoveryMap(o["ledger"])
	if !ok || schema != 1 || len(ledger) == 0 {
		return nil, fail("repair_ledger_invalid")
	}
	return ledger, nil
}
func (r *Recovery) repairInitialOrder(ctx context.Context, body, status recoveryObject) (recoveryObject, error) {
	current, err := r.repairLedger(ctx)
	if err != nil {
		return nil, err
	}
	pending := recoveryMap(current["pending_order_intent"])
	if status["pending_order"] != true || status["day_lane_flat"] != true || status["multi_day_held"] != false || !recoveryEqual(current["revision"], status["revision"]) {
		return nil, fail("repair_ledger_not_pending_entry")
	}
	positions := recoveryMap(current["state"])["positions"]
	opening := recoveryMap(pending["opening"])
	contracts, ok := recoveryInt(opening["Contracts"])
	if pending["client_order_id"] != body["client_order_id"] || pending["position_effect"] != "Open" || pending["lane"] != "day" || !ok || contracts != 1 || !repairNoPositions(positions) {
		return nil, fail("repair_order_scope_invalid")
	}
	authorization, err := repairRead(filepath.Join(r.paper, "workspace/execution/authorizations", recoveryString(body, "client_order_id")+".json"))
	if err != nil {
		return nil, err
	}
	if recoveryHash(authorization) != pending["authorization_sha256"] {
		return nil, fail("repair_authorization_changed")
	}
	result, err := r.objectCommand(ctx, []string{"docker", "exec", r.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-host-tool", "broker", "execution-reconcile", "--context", "/opt/aiql/workspace/automation/agent-paper-broker-context.json", "--client-order-id", recoveryString(body, "client_order_id"), "--refresh", "--format", "json"}, "repair_existing_order_unverified", 170*time.Second)
	if err != nil {
		return nil, err
	}
	data := recoveryMap(result["data"])
	if result["schema_version"] != "1" || result["tool"] != "broker" || result["command"] != "execution-reconcile" || result["status"] != "ok" || data["mode"] != "simulation" || data["client_order_id"] != body["client_order_id"] || data["matched"] != true || data["external_state_verified"] != true || data["state"] != "filled" || data["production_accessed"] != false {
		return nil, fail("repair_existing_order_unverified")
	}
	snapshot, err := r.snapshot(ctx)
	if err != nil {
		return nil, err
	}
	if snapshot["current_total_contracts"] != int64(1) || snapshot["position_count"] != int64(1) || snapshot["active_order_count"] != int64(0) || snapshot["unknown_order_count"] != int64(0) {
		return nil, fail("repair_existing_position_unverified")
	}
	risk := recoveryObject{}
	for _, k := range []string{"PositionID", "Lane", "StrategyID", "StrategyVersion", "ContractID", "Side", "Contracts", "PlannedLossTWD"} {
		v, ok := opening[k]
		if !ok {
			return nil, fail("repair_order_scope_invalid")
		}
		risk[k] = v
	}
	identity := recoveryObject{"pending_sha256": recoveryHash(recoveryCanonical(pending)), "entry_order_id": body["client_order_id"], "entry_cycle_id": pending["cycle_id"], "owner_task_id": pending["task_id"], "risk": risk}
	for _, k := range []string{"rule_sha256", "stop_price_points", "costs_twd"} {
		v, ok := pending[k]
		if !ok {
			return nil, fail("repair_order_scope_invalid")
		}
		identity[k] = v
	}
	return identity, nil
}
func repairNoPositions(v any) bool {
	if v == nil {
		return true
	}
	a, ok := v.([]any)
	return ok && len(a) == 0
}
func repairOrderScope(current, identity recoveryObject) error {
	value := recoveryMap(current["state"])["positions"]
	positions, ok := value.([]any)
	if value == nil {
		positions = []any{}
		ok = true
	}
	pending := recoveryMap(current["pending_order_intent"])
	if !ok || len(positions) > 1 {
		return fail("repair_order_scope_changed")
	}
	if len(pending) > 0 && pending["position_effect"] == "Open" {
		if len(positions) > 0 || recoveryHash(recoveryCanonical(pending)) != identity["pending_sha256"] {
			return fail("repair_order_scope_changed")
		}
		return nil
	}
	if len(positions) == 0 {
		if current["pending_order_intent"] != nil {
			return fail("repair_order_scope_changed")
		}
		return nil
	}
	held := recoveryMap(positions[0])
	for _, k := range []string{"entry_order_id", "entry_cycle_id", "owner_task_id", "rule_sha256", "stop_price_points", "costs_twd"} {
		if !recoveryEqual(held[k], identity[k]) {
			return fail("repair_order_scope_changed")
		}
	}
	for k, v := range recoveryMap(identity["risk"]) {
		if !recoveryEqual(recoveryMap(held["risk"])[k], v) {
			return fail("repair_order_scope_changed")
		}
	}
	if len(pending) > 0 && (pending["position_effect"] != "Close" || pending["client_order_id"] != strings.TrimSuffix(recoveryString(identity, "entry_order_id"), "-entry")+"-exit" || pending["lane"] != "day" || pending["task_id"] != identity["owner_task_id"] || pending["cycle_id"] != identity["entry_cycle_id"]) {
		return fail("repair_order_scope_changed")
	}
	return nil
}
func (r *Recovery) repairGate() (any, error) {
	stamp, err := r.gateObservation()
	if err != nil {
		return nil, err
	}
	if stamp == nil {
		return nil, fail("repair_safety_gate_required")
	}
	// Keep the existing on-disk transition marker compatible with Python's
	// (dev, inode, mtime_ns, ctime_ns, size, digest) observation. Production is
	// Linux; fallback fields support isolated tests on the development host.
	v := reflect.Indirect(reflect.ValueOf(stamp.info.Sys()))
	integer := func(name string) int64 {
		if v.IsValid() && v.Kind() == reflect.Struct {
			f := v.FieldByName(name)
			if f.IsValid() {
				switch f.Kind() {
				case reflect.Uint, reflect.Uint32, reflect.Uint64:
					return int64(f.Uint())
				case reflect.Int, reflect.Int32, reflect.Int64:
					return f.Int()
				}
			}
		}
		return 0
	}
	ctime := stamp.ModNS
	if v.IsValid() && v.Kind() == reflect.Struct {
		for _, name := range []string{"Ctim", "Ctimespec"} {
			f := v.FieldByName(name)
			if f.IsValid() && f.Kind() == reflect.Struct {
				sec, nano := f.FieldByName("Sec"), f.FieldByName("Nsec")
				if sec.IsValid() && nano.IsValid() {
					ctime = sec.Int()*1e9 + nano.Int()
					break
				}
			}
		}
	}
	return []any{integer("Dev"), integer("Ino"), stamp.ModNS, ctime, stamp.Size, stamp.SHA}, nil
}
func (r *Recovery) repairRuntime(ctx context.Context, group, action string, args ...string) (recoveryObject, error) {
	base := []string{"docker", "exec", r.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", group, action, "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3"}
	return r.repairMutation(ctx, append(base, args...), "repair_"+strings.ReplaceAll(action, "-", "_")+"_failed")
}
func (r *Recovery) repairMutation(ctx context.Context, args []string, code string) (recoveryObject, error) {
	if r.repairOperation == nil || len(args) < 4 || args[0] != "docker" || args[1] != "exec" || args[2] != r.cfg.Paper {
		return nil, fail("repair_mutation_intent_invalid")
	}
	if r.repairOperation["runtime_mutation_pending"] == true || r.repairOperation["image_mutation_pending"] == true {
		return nil, fail("repair_release_terminal_unknown")
	}
	id, err := r.currentContainerID(ctx)
	if err != nil {
		return nil, err
	}
	r.repairOperation["container_id"], r.repairOperation["runtime_mutation_pending"] = id, true
	if err = r.saveRepairOperation(); err != nil {
		return nil, fail("repair_release_terminal_unknown")
	}
	args = append([]string{}, args...)
	args[2] = id
	command := Command{Name: args[0], Args: args[1:], Timeout: 170 * time.Second}
	if files, ok := r.cfg.Locks.(interface{ Files() []*os.File }); ok {
		command.ExtraFiles = files.Files()
	}
	result, err := r.cfg.Runner.Run(ctx, command)
	if err != nil {
		return nil, fail("repair_release_terminal_unknown")
	}
	if result.ExitCode != 0 {
		return nil, fail("repair_release_terminal_unknown")
	}
	lines := bytes.Split(bytes.TrimSpace(result.Stdout), []byte("\n"))
	value, err := recoveryJSON(lines[len(lines)-1])
	if err != nil || recoveryString(value, "status") == "" {
		return nil, fail("repair_release_terminal_unknown")
	}
	if recoveryHas(args, "/opt/aiql/tools/ops/bin/ops.py") && (value["status"] != "ok" || len(recoveryMap(value["data"])) == 0) {
		return nil, fail("repair_release_terminal_unknown")
	}
	r.repairOperation["runtime_mutation_pending"] = false
	if err = r.saveRepairOperation(); err != nil {
		return nil, fail("repair_release_terminal_unknown")
	}
	return value, nil
}
func (r *Recovery) repairAdmit(ctx context.Context, selected repairCandidate, guard func() error) error {
	meta := selected.metadata
	for _, ref := range meta["artifacts"].([]any) {
		_, raw, err := repairReference(selected.directory, ref, true)
		if err != nil {
			return err
		}
		target := filepath.Join(r.paper, filepath.FromSlash(recoveryString(recoveryMap(ref), "path")))
		if recoveryExists(target) {
			old, err := repairRead(target)
			if err != nil || !bytes.Equal(old, raw) {
				return fail("repair_immutable_artifact_conflict")
			}
		} else {
			if err = repairWrite(target, raw); err != nil {
				return err
			}
			if err = r.cfg.ShareFile(target); err != nil {
				return fail("repair_file_invalid")
			}
		}
	}
	temporary := filepath.Join(r.paper, "runtime/agent-paper-control-context.pending.json")
	if recoveryExists(temporary) {
		raw, err := repairRead(temporary)
		if err != nil || !bytes.Equal(raw, selected.contextRaw) {
			return fail("repair_context_collision")
		}
	} else {
		if err := repairWrite(temporary, selected.contextRaw); err != nil {
			return err
		}
		if err := r.cfg.ShareFile(temporary); err != nil {
			return fail("repair_file_invalid")
		}
	}
	defer os.Remove(temporary)
	contextPath := "/var/lib/aiql/agent-paper-control-context.pending.json"
	ops := func(args ...string) error {
		base := []string{"docker", "exec", r.cfg.Paper, "/opt/venv/bin/python", "-B", "/opt/aiql/tools/ops/bin/ops.py", "--db", "/var/lib/aiql/runtime.sqlite3"}
		_, err := r.repairMutation(ctx, append(base, args...), "repair_admission_failed")
		return err
	}
	if err := ops("release", "create", "--manifest", recoveryString(meta, "manifest_path")); err != nil {
		return err
	}
	if _, err := r.repairRuntime(ctx, "paper-day", "rehearse-control", "--task-context", contextPath); err != nil {
		return err
	}
	if err := ops("release", "activate-experimental-paper", "--release-id", recoveryString(meta, "release_id"), "--entry", recoveryString(meta, "entry_path"), "--task-context", contextPath); err != nil {
		return err
	}
	unlock, err := r.lock(ctx, "agent-paper-safety.lock")
	if err != nil {
		return err
	}
	err = guard()
	_ = unlock()
	if err != nil {
		return err
	}
	_, err = r.repairRuntime(ctx, "paper-day", "activate", "--task-context", contextPath, "--install-context", "/var/lib/aiql/agent-paper-runtime-context.json")
	if err != nil {
		return err
	}
	return guard()
}

func (r *Recovery) repair(ctx context.Context, encoded string) (RecoveryResult, error) {
	body, err := r.repairRequest(encoded)
	if err != nil {
		return nil, err
	}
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
	if err = r.paused(ctx); err != nil {
		return nil, err
	}
	services, err := r.serviceState(ctx, false)
	if err != nil {
		return nil, err
	}
	gate, err := r.repairGate()
	if err != nil {
		return nil, err
	}
	if recoveryExists(filepath.Join(r.host, "paper-switch.pending.json")) {
		return nil, fail("repair_other_operation_pending")
	}
	pendingPath := filepath.Join(r.host, "portfolio-repair.pending.json")
	var saved recoveryObject
	var selected repairCandidate
	if recoveryExists(pendingPath) {
		saved, err = repairObject(pendingPath)
		if err != nil {
			return nil, err
		}
		schema, ok := recoveryInt(saved["schema"])
		if !ok || schema != 1 || !recoveryHas([]string{"prepared", "image_started", "paired", "safety_started"}, recoveryString(saved, "phase")) || !recoveryEqual(saved["request"], repairWithout(body, "issued_at", "expires_at")) || !recoveryEqual(saved["gate"], gate) {
			return nil, fail("repair_pending_binding_changed")
		}
		if saved["release_terminal_unknown"] == true {
			return nil, fail("repair_release_terminal_unknown")
		}
		if saved["runtime_mutation_pending"] == true || saved["image_mutation_pending"] == true || saved["phase"] == "prepared" || saved["phase"] == "image_started" {
			return nil, fail("repair_release_terminal_unknown")
		}
		source, err := base64.StdEncoding.DecodeString(recoveryString(saved, "context"))
		if err != nil {
			return nil, fail("repair_evidence_invalid")
		}
		selected, err = r.repairPlan(body, source)
		if err != nil {
			return nil, err
		}
		if selected.metadataSHA != saved["metadata_sha256"] {
			return nil, fail("repair_candidate_binding_invalid")
		}
	} else {
		before, status, err := r.bindings(ctx)
		if err != nil {
			return nil, err
		}
		if recoveryExists(filepath.Join(r.paper, "runtime/agent-paper-control-context.pending.json")) {
			return nil, fail("repair_control_context_busy")
		}
		for _, k := range repairBindingKeys {
			if before[k] != body[k] {
				return nil, fail("repair_source_binding_changed")
			}
		}
		selected, err = r.repairPlan(body, nil)
		if err != nil {
			return nil, err
		}
		identity, err := r.repairInitialOrder(ctx, body, status)
		if err != nil {
			return nil, err
		}
		after, _, err := r.bindings(ctx)
		if err != nil {
			return nil, err
		}
		if err = recoverySame(before, after); err != nil {
			return nil, err
		}
		if err = r.repairGuardState(ctx, services, gate); err != nil {
			return nil, err
		}
		states, err := r.units(ctx, []string{repairReview})
		if err != nil {
			return nil, err
		}
		review := states[repairReview]
		if !(review["UnitFileState"] == "enabled" && review["ActiveState"] == "active") && !(review["UnitFileState"] == "disabled" && review["ActiveState"] == "inactive") {
			return nil, fail("repair_review_state_invalid")
		}
		source, err := repairRead(r.contextPath)
		if err != nil {
			return nil, err
		}
		ledger, err := r.repairLedger(ctx)
		if err != nil {
			return nil, err
		}
		saved = recoveryObject{"schema": 1, "request": repairWithout(body, "issued_at", "expires_at"), "metadata_sha256": selected.metadataSHA, "context": base64.StdEncoding.EncodeToString(source), "gate": gate, "phase": "prepared", "ledger_sha256": recoveryHash(recoveryCanonical(ledger)), "entry_identity": identity, "review_enabled": review["UnitFileState"] == "enabled"}
		process, err := deploymentCurrentProcess()
		if err != nil {
			return nil, err
		}
		stamp, err := r.gateObservation()
		if err != nil {
			return nil, err
		}
		saved["process"], saved["gate_proof"] = process, deploymentGateProof(stamp)
		saved["authorization_sha256"] = recoveryMap(ledger["pending_order_intent"])["authorization_sha256"]
		if err = repairWrite(pendingPath, recoveryCanonical(saved)); err != nil {
			return nil, err
		}
	}
	r.repairOperation = saved
	defer func() { r.repairOperation = nil }()
	guard := func() error {
		if err := r.paused(ctx); err != nil {
			return err
		}
		if err := r.repairGuardState(ctx, services, saved["gate"]); err != nil {
			return err
		}
		_, err := r.repairRequest(encoded)
		return err
	}
	phase := func(name string) error {
		saved["phase"] = name
		return repairWrite(pendingPath, recoveryCanonical(saved))
	}
	result, err := r.repairTransition(ctx, body, saved, selected, pendingPath, guard, phase)
	if err != nil {
		r.repairRollback(ctx, body, saved, pendingPath, services, err)
		return nil, err
	}
	return result, nil
}
func (r *Recovery) repairGuardState(ctx context.Context, services recoveryUnits, gate any) error {
	if err := r.unchangedServices(ctx, services, false); err != nil {
		return fail("repair_state_changed")
	}
	current, err := r.repairGate()
	if err != nil {
		return err
	}
	if !recoveryEqual(current, gate) {
		return fail("repair_state_changed")
	}
	if r.repairOperation != nil && r.repairOperation["gate_proof"] != nil {
		stamp, err := r.gateObservation()
		if err != nil || !recoveryEqual(deploymentGateProof(stamp), r.repairOperation["gate_proof"]) {
			return fail("repair_state_changed")
		}
	}
	return nil
}
func (r *Recovery) repairTransition(ctx context.Context, body, saved recoveryObject, selected repairCandidate, pendingPath string, guard func() error, phase func(string) error) (RecoveryResult, error) {
	if _, err := r.command(ctx, []string{"systemctl", "disable", "--now", repairReview}, "recovery_command_failed", 10*time.Second); err != nil {
		return nil, err
	}
	states, err := r.units(ctx, []string{"aiql-daily-review.service"})
	if err != nil {
		return nil, err
	}
	review := states["aiql-daily-review.service"]
	if !recoveryHas([]string{"inactive", "failed"}, review["ActiveState"]) || review["Job"] != "" && review["Job"] != "0" {
		return nil, fail("repair_review_busy")
	}
	if saved["phase"] == "prepared" || saved["phase"] == "image_started" {
		if err = guard(); err != nil {
			return nil, err
		}
		if err = phase("image_started"); err != nil {
			return nil, err
		}
		imageRaw, err := repairRead(filepath.Join(r.cfg.Root, "deployments/paper.current"))
		if err != nil {
			return nil, err
		}
		image := strings.TrimSpace(string(imageRaw))
		if image != body["image_digest"] && image != body["target_image_digest"] {
			return nil, fail("repair_image_changed")
		}
		if image != body["target_image_digest"] {
			if err = r.repairImage(ctx, recoveryString(body, "target_image_digest")); err != nil {
				return nil, err
			}
		}
		var active []byte
		if recoveryExists(r.contextPath) {
			active, err = repairRead(r.contextPath)
			if err != nil {
				return nil, fail("repair_active_context_changed")
			}
		}
		old, err := base64.StdEncoding.DecodeString(recoveryString(saved, "context"))
		if err != nil {
			return nil, fail("repair_evidence_invalid")
		}
		if active != nil && !bytes.Equal(active, old) && !bytes.Equal(active, selected.contextRaw) {
			return nil, fail("repair_active_context_changed")
		}
		if !bytes.Equal(active, selected.contextRaw) {
			if err = r.repairAdmit(ctx, selected, guard); err != nil {
				return nil, err
			}
		}
		if err = phase("paired"); err != nil {
			return nil, err
		}
	}
	binding, _, err := r.bindings(ctx)
	if err != nil {
		return nil, err
	}
	if binding["release_id"] != body["target_release_id"] || binding["image_digest"] != body["target_image_digest"] || binding["program_sha256"] != selected.programSHA || binding["context_sha256"] != recoveryHash(selected.contextRaw) {
		return nil, fail("repair_target_binding_invalid")
	}
	return r.repairCompleteSafety(ctx, body, saved, pendingPath, binding, guard, phase, "portfolio_repaired_paused")
}
func (r *Recovery) repairCompleteSafety(ctx context.Context, body, saved recoveryObject, pendingPath string, binding recoveryObject, guard func() error, phase func(string) error, terminalStatus string) (RecoveryResult, error) {
	var err error
	if err = guard(); err != nil {
		return nil, err
	}
	if err = phase("safety_started"); err != nil {
		return nil, err
	}
	if err = r.repairSafety(ctx, body, saved, guard); err != nil {
		return nil, err
	}
	snapshot, err := r.snapshot(ctx)
	if err != nil {
		return nil, err
	}
	if snapshot["safe_for_resume"] != true {
		return nil, fail("repair_final_broker_not_flat")
	}
	after, status, err := r.bindings(ctx)
	if err != nil {
		return nil, err
	}
	if err = recoverySame(binding, after); err != nil {
		return nil, err
	}
	if err = recoveryFlat(status); err != nil {
		return nil, err
	}
	if err = guard(); err != nil {
		return nil, err
	}
	if saved["review_enabled"] == true {
		if err = r.repairRestoreReview(ctx); err != nil {
			return nil, err
		}
	}
	unlock, err := r.lock(ctx, "agent-paper-safety.lock")
	if err != nil {
		return nil, err
	}
	defer unlock()
	if err = guard(); err != nil {
		return nil, err
	}
	if err = r.staticSame(ctx, binding); err != nil {
		return nil, err
	}
	if err = recoveryFresh(snapshot, r.now()); err != nil {
		return nil, err
	}
	if err = os.Remove(pendingPath); err != nil {
		return nil, fail("repair_file_invalid")
	}
	result := RecoveryResult{"status": terminalStatus, "gate_present": true, "safe_for_resume": false, "reconciled": true, "timers_enabled_active": false, "missed_entries_replayed": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
	if terminalStatus == "portfolio_repair_original_restored_paused" {
		result["original_restored"] = true
	}
	for _, k := range repairBindingKeys {
		result[k] = after[k]
	}
	for k, v := range snapshot {
		if k != "safe_for_resume" {
			result[k] = v
		}
	}
	return result, nil
}
func (r *Recovery) repairSafety(ctx context.Context, body, saved recoveryObject, guard func() error) error {
	unlock, err := r.lock(ctx, "agent-paper-safety.lock")
	if err != nil {
		return err
	}
	if err = guard(); err != nil {
		_ = unlock()
		return err
	}
	ledger, err := r.repairLedger(ctx)
	if err != nil {
		_ = unlock()
		return err
	}
	if err = repairOrderScope(ledger, recoveryMap(saved["entry_identity"])); err != nil {
		_ = unlock()
		return err
	}
	_ = unlock()
	id := recoveryString(body, "client_order_id")
	day := id[12:16] + "-" + id[16:18] + "-" + id[18:20]
	closed, err := r.runtimeCode(ctx, "close-day", "repair_safe_close_failed", "--session", "day", "--trading-date", day, "--close-reason", "safety_flatten")
	if err != nil {
		return err
	}
	if closed["status"] != "day_lane_flat" || closed["simulation"] != true || closed["live_effect"] != "none" {
		return fail("repair_close_terminal_invalid")
	}
	if err = recoveryFlat(closed); err != nil {
		return err
	}
	reconciled, err := r.runtimeCode(ctx, "reconcile", "repair_reconcile_failed", "--session", "day", "--trading-date", day)
	if err != nil {
		return err
	}
	if reconciled["status"] != "reconciled" || reconciled["simulation"] != true || reconciled["live_effect"] != "none" {
		return fail("repair_reconcile_terminal_invalid")
	}
	if err = recoveryFlat(reconciled); err != nil {
		return err
	}
	return guard()
}
func (r *Recovery) repairRestoreReview(ctx context.Context) error {
	_, err := r.command(ctx, []string{"systemctl", "enable", "--now", repairReview}, "recovery_command_failed", 10*time.Second)
	return err
}
func (r *Recovery) repairRollback(ctx context.Context, body, saved recoveryObject, pending string, services recoveryUnits, cause error) {
	ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 12*time.Minute)
	defer cancel()
	var failure *Failure
	errors.As(cause, &failure)
	code := ""
	if failure != nil {
		code = failure.Code
	}
	switch saved["phase"] {
	case "prepared":
		if saved["review_enabled"] == true && r.repairRestoreReview(ctx) != nil {
			return
		}
		_ = os.Remove(pending)
	case "image_started":
		if code == "repair_release_terminal_unknown" {
			saved["release_terminal_unknown"] = true
			_ = repairWrite(pending, recoveryCanonical(saved))
			return
		}
		if code == "repair_active_context_changed" || code == "repair_state_changed" {
			return
		}
		if r.repairGuardState(ctx, services, saved["gate"]) != nil {
			return
		}
		ledger, err := r.repairLedger(ctx)
		if err != nil || recoveryHash(recoveryCanonical(ledger)) != saved["ledger_sha256"] {
			return
		}
		if err = r.repairImage(ctx, recoveryString(body, "image_digest")); err != nil {
			return
		}
		raw, err := base64.StdEncoding.DecodeString(recoveryString(saved, "context"))
		if err != nil || repairWrite(r.contextPath, raw) != nil || r.cfg.ShareFile(r.contextPath) != nil {
			return
		}
		original, _, err := r.bindings(ctx)
		if err != nil {
			return
		}
		for _, k := range repairBindingKeys {
			if original[k] != body[k] {
				return
			}
		}
		if r.paused(ctx) != nil {
			return
		}
		if saved["review_enabled"] == true && r.repairRestoreReview(ctx) != nil {
			return
		}
		_ = os.Remove(pending)
	}
}
