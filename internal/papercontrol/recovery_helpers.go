package papercontrol

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"math"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"strings"
	"time"
)

var recoverySHA = regexp.MustCompile(`^[a-f0-9]{64}$`)
var recoveryID = regexp.MustCompile(`^[A-Za-z0-9._-]{1,128}$`)

// recoveryImage is the Runtime image identity: the Docker image ID, a content
// hash the local build assigns (docker image inspect --format '{{.Id}}'). No
// registry is involved; a container's identity is compared through the same
// field ({{.Image}} on docker inspect), never through the name it was created
// with.
var recoveryImage = regexp.MustCompile(`^sha256:[a-f0-9]{64}$`)
var recoveryEncoded = regexp.MustCompile(`^[A-Za-z0-9_-]+$`)
var recoveryDate = regexp.MustCompile(`^[0-9]{4}-[0-9]{2}-[0-9]{2}$`)
var brokerFailurePattern = regexp.MustCompile(`broker simulation-snapshot failed: ([a-z0-9_]+)`)
var recoveryBrokerCodes = strings.Fields("sdk_unavailable secret_unavailable invalid_context context_required simulation_required simulation_account_unavailable simulation_snapshot_failed simulation_snapshot_invalid broker_snapshot_failed internal_error host_tool_timeout host_tool_failed host_tool_response_invalid broker_timeout broker_unreachable authentication_rejected access_restricted broker_service_error")
var recoveryPortfolioTimers = []string{"aiql-portfolio-paper-tick.timer"}
var recoveryLegacyTimers = []string{"aiql-agent-paper-decision-premarket.timer", "aiql-agent-paper-decision-intraday.timer", "aiql-agent-paper-session.timer", "aiql-agent-paper-eod.timer", "aiql-agent-paper-recovery-activate.timer", "aiql-agent-paper-recovery-premarket.timer", "aiql-agent-paper-recovery-session.timer", "aiql-agent-paper-normal-schedule-restore.timer"}
var recoveryTrialTimers = []string{"aiql-qualified-paper-trial-decision-premarket.timer", "aiql-qualified-paper-trial-decision-intraday.timer", "aiql-qualified-paper-trial-session.timer", "aiql-qualified-paper-trial-eod.timer"}
var recoveryServices = []string{"aiql-agent-paper-decision-premarket.service", "aiql-agent-paper-decision-intraday.service", "aiql-agent-paper-session.service", "aiql-agent-paper-eod.service", "aiql-agent-paper-failure-safety.service", "aiql-portfolio-paper-tick.service", "aiql-portfolio-paper-failure-safety.service", "aiql-qualified-paper-trial-decision-premarket.service", "aiql-qualified-paper-trial-decision-intraday.service", "aiql-qualified-paper-trial-session.service", "aiql-qualified-paper-trial-eod.service", "aiql-qualified-paper-trial-failure-safety.service", "aiql-agent-paper-recovery-activate.service", "aiql-agent-paper-recovery-premarket.service", "aiql-agent-paper-recovery-session.service", "aiql-agent-paper-normal-schedule-restore.service"}

type RecoveryResult map[string]any
type recoveryObject map[string]any
type recoveryUnits map[string]map[string]string
type Recovery struct {
	cfg                                                    Config
	paper, host, contextPath, brokerContext, gate, program string
	ownedGate                                              recoveryObject
	ownedGateStamp                                         *recoveryGateStamp
	runtimeUnknownGate                                     *recoveryGateStamp
	runtimeUnknownIDs                                      []string
	runtimeGeneration                                      string
	runtimeCommandStamp                                    *recoveryGateStamp
	approvedDeploymentResume                               bool
	completingRecovery                                     bool
	approvedDeploymentGate                                 *recoveryGateStamp
	beforeGateRemoval                                      func(recoveryObject, *recoveryGateStamp) error
	abortGateRemoval                                       func() error
	repairOperation                                        recoveryObject
	repairProcessStopped                                   func(recoveryObject) (bool, error)
}

func NewRecovery(cfg Config) (*Recovery, error) {
	if cfg.Root == "" || cfg.StateDir == "" || cfg.Runner == nil || cfg.Locks == nil {
		return nil, fail("recovery_configuration_invalid")
	}
	if cfg.Now == nil {
		cfg.Now = time.Now
	}
	if cfg.ShareFile == nil {
		cfg.ShareFile = func(string) error { return nil }
	}
	if cfg.Paper == "" {
		cfg.Paper = "aiql-operational"
	}
	if cfg.HostControl == "" {
		cfg.HostControl = "/usr/local/bin/aiql-host"
	}
	if cfg.Tools == "" {
		cfg.Tools = "/usr/local/bin/aiql-paper-tools"
	}
	paper := filepath.Join(cfg.Root, "paper")
	return &Recovery{cfg: cfg, paper: paper, host: cfg.StateDir, contextPath: filepath.Join(paper, "runtime/agent-paper-runtime-context.json"), brokerContext: filepath.Join(paper, "workspace/automation/agent-paper-broker-context.json"), gate: filepath.Join(cfg.StateDir, "RECOVERY_REQUIRES_RECONCILIATION")}, nil
}
func recoveryHas(ss []string, v string) bool {
	for _, s := range ss {
		if s == v {
			return true
		}
	}
	return false
}
func recoveryString(o recoveryObject, k string) string { v, _ := o[k].(string); return v }
func recoveryMap(v any) recoveryObject {
	if o, ok := v.(map[string]any); ok {
		return o
	}
	if o, ok := v.(recoveryObject); ok {
		return o
	}
	return recoveryObject{}
}
func recoveryInt(v any) (int64, bool) {
	n, ok := v.(json.Number)
	if ok {
		i, e := n.Int64()
		return i, e == nil
	}
	switch i := v.(type) {
	case int:
		return int64(i), true
	case int64:
		return i, true
	}
	return 0, false
}
func recoveryEqual(a, b any) bool {
	x, _ := json.Marshal(a)
	y, _ := json.Marshal(b)
	var left, right any
	dx, dy := json.NewDecoder(bytes.NewReader(x)), json.NewDecoder(bytes.NewReader(y))
	dx.UseNumber()
	dy.UseNumber()
	return dx.Decode(&left) == nil && dy.Decode(&right) == nil && reflect.DeepEqual(left, right)
}
func recoveryJSON(raw []byte) (recoveryObject, error) {
	var value recoveryObject
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	if err := dec.Decode(&value); err != nil || value == nil {
		return nil, fail("recovery_evidence_invalid")
	}
	var tail any
	if dec.Decode(&tail) != io.EOF {
		return nil, fail("recovery_evidence_invalid")
	}
	return value, nil
}
func recoveryCanonical(value any) []byte { raw, _ := json.Marshal(value); return append(raw, '\n') }
func recoveryHash(raw []byte) string     { v := sha256.Sum256(raw); return hex.EncodeToString(v[:]) }
func recoveryRead(path string, limit int64) ([]byte, error) {
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() > limit {
		return nil, fail("context_file_unavailable")
	}
	f, err := os.Open(path)
	if err != nil {
		return nil, fail("context_file_unavailable")
	}
	defer f.Close()
	opened, err := f.Stat()
	if err != nil || !os.SameFile(info, opened) {
		return nil, fail("context_file_unavailable")
	}
	raw, err := io.ReadAll(io.LimitReader(f, limit+1))
	after, e := f.Stat()
	if err != nil || e != nil || int64(len(raw)) > limit || after.Size() != opened.Size() || !after.ModTime().Equal(opened.ModTime()) {
		return nil, fail("context_file_unavailable")
	}
	last, e := os.Lstat(path)
	if e != nil || !os.SameFile(last, opened) {
		return nil, fail("context_file_unavailable")
	}
	return raw, nil
}
func recoveryDigest(path string) (string, error) {
	raw, err := recoveryRead(path, 128*1024)
	if err != nil {
		return "", err
	}
	return recoveryHash(raw), nil
}
func recoveryExists(path string) bool {
	_, err := os.Lstat(path)
	return !errors.Is(err, os.ErrNotExist)
}
func recoveryNonce() string {
	var raw [16]byte
	_, err := rand.Read(raw[:])
	if err != nil {
		return ""
	}
	return hex.EncodeToString(raw[:])
}
func recoveryDecode(encoded string) (recoveryObject, error) {
	if len(encoded) < 1 || len(encoded) > 8192 || !recoveryEncoded.MatchString(encoded) {
		return nil, fail("portfolio_recovery_request_invalid")
	}
	raw, err := base64.RawURLEncoding.DecodeString(encoded)
	if err != nil {
		return nil, fail("portfolio_recovery_request_invalid")
	}
	return recoveryJSON(raw)
}
func (r *Recovery) now() time.Time { return r.cfg.Now().In(time.FixedZone("Asia/Taipei", 8*3600)) }
func (r *Recovery) emit(stage, code string, exit int, details map[string]any) {
	if r.cfg.Emit == nil {
		return
	}
	// A diagnostic sink cannot delay or replace the actual failure result.
	defer func() { _ = recover() }()
	d := map[string]any{"tool_exit_code": exit}
	for k, v := range details {
		d[k] = v
	}
	r.cfg.Emit(Event{Stage: stage, Status: "failed", ErrorCode: code, At: r.now(), Details: d})
}
func recoveryFailureDetails(o recoveryObject) map[string]any {
	allowed := map[string]string{"failure_stage": "context session_login account orders_refresh orders_read orders_normalize margin positions_read positions_normalize snapshot_build artifact_write", "failure_kind": "timeout connection authentication permission maintenance provider invalid_data local_io unknown", "exception_type": "CliError TimeoutError ConnectTimeout ReadTimeout ConnectionError PermissionError FileNotFoundError OSError ValueError TypeError KeyError IndexError AttributeError RuntimeError APIError OtherError ShioajiTimeoutError AuthError TokenError CaError CaExpiredError CaPasswordError AccountNotSignError AccountNotProvideError SystemMaintenance ServerError ValidationError BadRequestError ShioajiValueError ShioajiTypeError ShioajiConnectionError ShioajiPermissionError"}
	out := map[string]any{}
	for k, v := range allowed {
		if s, ok := o[k].(string); ok && recoveryHas(strings.Fields(v), s) {
			out[k] = s
		}
	}
	if v, ok := recoveryInt(o["elapsed_ms"]); ok && v >= 0 && v <= 150000 {
		out["elapsed_ms"] = v
	}
	if v, ok := recoveryInt(o["provider_code"]); ok && (v == 400 || v == 401 || v == 422 || v == 503) {
		out["provider_code"] = v
	}
	return out
}
func (r *Recovery) command(ctx context.Context, args []string, code string, timeout time.Duration) ([]byte, error) {
	if len(args) == 0 {
		return nil, fail(code)
	}
	cmd := Command{Name: args[0], Args: args[1:], Timeout: timeout}
	if f, ok := r.cfg.Locks.(interface{ Files() []*os.File }); ok {
		cmd.ExtraFiles = f.Files()
	}
	result, err := r.cfg.Runner.Run(ctx, cmd)
	if err != nil {
		return nil, fail(code)
	}
	if result.ExitCode != 0 {
		safe := code
		details := map[string]any{}
		lines := bytes.Split(bytes.TrimSpace(result.Stdout), []byte("\n"))
		payload, _ := recoveryJSON(lines[len(lines)-1])
		e := recoveryMap(payload["error"])
		if recoveryHas(recoveryBrokerCodes, recoveryString(e, "code")) {
			safe = recoveryString(e, "code")
		}
		if code == "broker_snapshot_failed" && payload["schema_version"] == "1" && payload["tool"] == "broker" && payload["command"] == "simulation-snapshot" && payload["status"] == "error" {
			details = recoveryFailureDetails(recoveryMap(e["details"]))
		}
		if safe == code {
			m := brokerFailurePattern.FindSubmatch(result.Stderr)
			if len(m) > 1 && recoveryHas(recoveryBrokerCodes, string(m[1])) {
				safe = string(m[1])
			}
		}
		r.emit(code, safe, result.ExitCode, details)
		return nil, &Failure{Code: safe, Details: details}
	}
	return bytes.TrimSpace(result.Stdout), nil
}
func (r *Recovery) objectCommand(ctx context.Context, args []string, code string, timeout time.Duration) (recoveryObject, error) {
	raw, err := r.command(ctx, args, code, timeout)
	if err != nil {
		return nil, err
	}
	lines := bytes.Split(raw, []byte("\n"))
	o, err := recoveryJSON(lines[len(lines)-1])
	if err != nil {
		return nil, fail(code)
	}
	return o, nil
}
func (r *Recovery) runtime(ctx context.Context, action string, args ...string) (recoveryObject, error) {
	return r.runtimeCode(ctx, action, "portfolio_runtime_failed", args...)
}
func (r *Recovery) runtimeCode(ctx context.Context, action, code string, args ...string) (recoveryObject, error) {
	base := []string{"docker", "exec", r.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-portfolio", action, "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3", "--task-context", r.program}
	return r.objectCommand(ctx, append(base, args...), code, 170*time.Second)
}
func (r *Recovery) lock(ctx context.Context, name string) (Unlock, error) {
	u, e := r.cfg.Locks.Lock(ctx, filepath.Join(r.host, name), 0)
	if e != nil {
		return nil, fail("recovery_control_busy")
	}
	return u, nil
}
func (r *Recovery) units(ctx context.Context, names []string) (recoveryUnits, error) {
	args := append([]string{"systemctl", "show"}, names...)
	args = append(args, "--property=Id,LoadState,UnitFileState,ActiveState,Job,InvocationID,Result,ExecMainStatus")
	raw, err := r.command(ctx, args, "recovery_command_failed", 3*time.Second)
	if err != nil {
		return nil, err
	}
	out := recoveryUnits{}
	for _, block := range strings.Split(strings.ReplaceAll(string(raw), "\r\n", "\n"), "\n\n") {
		state := map[string]string{}
		for _, line := range strings.Split(block, "\n") {
			k, v, ok := strings.Cut(line, "=")
			if ok {
				state[k] = v
			}
		}
		id := state["Id"]
		if !recoveryHas(names, id) || out[id] != nil {
			return nil, fail("recovery_unit_state_invalid")
		}
		out[id] = state
	}
	if len(out) != len(names) {
		return nil, fail("recovery_unit_state_invalid")
	}
	return out, nil
}
func recoveryAllTimers() []string {
	out := append([]string{}, recoveryPortfolioTimers...)
	out = append(out, recoveryLegacyTimers...)
	return append(out, recoveryTrialTimers...)
}
func (r *Recovery) trialAbsent() error {
	paths := []string{filepath.Join(r.paper, "runtime/qualified-single-day-paper-trial-runtime-context.json")}
	if v := r.cfg.Configuration["runtime_state_dir"]; v != "" {
		paths = append(paths, filepath.Join(v, "qualified-single-day-paper-trial-runtime-context.json"))
	}
	for _, p := range paths {
		if recoveryExists(p) {
			return fail("trial_context_present")
		}
	}
	return nil
}
func (r *Recovery) paused(ctx context.Context) error {
	if err := r.trialAbsent(); err != nil {
		return err
	}
	states, err := r.units(ctx, recoveryAllTimers())
	if err != nil {
		return err
	}
	for name, s := range states {
		if !recoveryHas(recoveryPortfolioTimers, name) && s["LoadState"] == "not-found" && s["ActiveState"] == "inactive" && (s["Job"] == "" || s["Job"] == "0") {
			continue
		}
		if s["LoadState"] != "loaded" || s["UnitFileState"] != "disabled" || s["ActiveState"] != "inactive" {
			return fail("portfolio_timers_not_paused")
		}
	}
	return nil
}
func (r *Recovery) enabled(ctx context.Context) error {
	states, err := r.units(ctx, recoveryAllTimers())
	if err != nil {
		return err
	}
	for name, s := range states {
		if !recoveryHas(recoveryPortfolioTimers, name) && s["LoadState"] == "not-found" && s["ActiveState"] == "inactive" && (s["Job"] == "" || s["Job"] == "0") {
			continue
		}
		want, active := "disabled", "inactive"
		code := "legacy_timer_mixed"
		if recoveryHas(recoveryPortfolioTimers, name) {
			want, active, code = "enabled", "active", "portfolio_timer_enable_failed"
		}
		if s["UnitFileState"] != want || s["ActiveState"] != active {
			return fail(code)
		}
	}
	return nil
}
func (r *Recovery) serviceState(ctx context.Context, cash bool) (recoveryUnits, error) {
	if cash {
		if err := r.trialAbsent(); err != nil {
			return nil, err
		}
	}
	states, err := r.units(ctx, recoveryServices)
	if err != nil {
		return nil, err
	}
	for name, s := range states {
		if s["LoadState"] == "not-found" && s["ActiveState"] == "inactive" && (s["Job"] == "" || s["Job"] == "0") && name != "aiql-portfolio-paper-tick.service" && name != "aiql-portfolio-paper-failure-safety.service" {
			continue
		}
		allowed := []string{"inactive", "failed"}
		if cash && name == "aiql-portfolio-paper-tick.service" {
			allowed = append(allowed, "active", "activating")
		}
		if s["LoadState"] != "loaded" || !recoveryHas(allowed, s["ActiveState"]) || (!(cash && name == "aiql-portfolio-paper-tick.service") && s["Job"] != "" && s["Job"] != "0") {
			return nil, fail("portfolio_service_not_idle")
		}
	}
	return states, nil
}
func recoveryFlat(status recoveryObject) error {
	if status["pending_order"] != false || status["day_lane_flat"] != true || status["multi_day_held"] != false {
		return fail("portfolio_ledger_not_flat")
	}
	return nil
}
func recoveryPositionObservation(value any) any {
	rows, ok := value.([]any)
	if !ok || len(rows) > 2 {
		return nil
	}
	out := []any{}
	codePattern := regexp.MustCompile(`^TMF(?:[0-9]{6}|[A-L][0-9])$`)
	for _, v := range rows {
		o, ok := v.(map[string]any)
		if !ok {
			return nil
		}
		item := map[string]any{"code": nil, "direction": nil}
		if s, ok := o["code"].(string); ok && codePattern.MatchString(s) {
			item["code"] = s
		}
		if o["direction"] == "Buy" || o["direction"] == "Sell" {
			item["direction"] = o["direction"]
		}
		for _, k := range []string{"quantity", "price", "last_price", "pnl"} {
			item[k] = nil
			var n float64
			valid := false
			switch v := o[k].(type) {
			case json.Number:
				n, _ = v.Float64()
				valid = true
			case float64:
				n = v
				valid = true
			case int:
				n = float64(v)
				valid = true
			}
			if valid && !math.IsNaN(n) && !math.IsInf(n, 0) && math.Abs(n) <= 1e12 {
				item[k] = n
			}
		}
		out = append(out, item)
	}
	return out
}
func recoverySame(a, b any) error {
	if !reflect.DeepEqual(a, b) {
		return fail("portfolio_binding_changed")
	}
	return nil
}
