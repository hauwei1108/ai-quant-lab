package papercontrol

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"
)

type recoveryTestLocks struct {
	held   map[string]int
	onLock func(path string)
}

func (l *recoveryTestLocks) Lock(_ context.Context, path string, _ time.Duration) (Unlock, error) {
	if l.onLock != nil {
		l.onLock(path)
	}
	l.held[path]++
	return func() error { l.held[path]--; return nil }, nil
}
func (l *recoveryTestLocks) Owned(path string) bool { return l.held[path] > 0 }

type recoveryTestRunner func(context.Context, Command) (CommandResult, error)

func (f recoveryTestRunner) Run(ctx context.Context, c Command) (CommandResult, error) {
	return f(ctx, c)
}

// retiredTrialTimers are the retired single-day Trial timers an old host may
// still have enabled; they stay part of the paused-schedule proof.
var retiredTrialTimers = []string{"aiql-qualified-paper-trial-decision-premarket.timer", "aiql-qualified-paper-trial-decision-intraday.timer", "aiql-qualified-paper-trial-session.timer", "aiql-qualified-paper-trial-eod.timer"}

type recoveryFixture struct {
	t                                                                                      *testing.T
	r                                                                                      *Recovery
	locks                                                                                  *recoveryTestLocks
	now                                                                                    time.Time
	image                                                                                  string
	active, pending, dayHeld, multiHeld                                                    bool
	positions, unknown, activeOrders                                                       int
	rows                                                                                   any
	invocation                                                                             string
	gateTouch, changeEnable, changeSnapshot, enableFail, reconcileFail, trial, trialQueued bool
	calls                                                                                  []Command
	events                                                                                 []Event
	before                                                                                 func(Command)
	snapshotMutate                                                                         func(recoveryObject, recoveryObject)
	artifactPath                                                                           func(string) string
	artifactSHA                                                                            string
	override                                                                               func(Command) (CommandResult, bool)
	// judgments are the Host's `record-judgment` calls, keyed by flag.
	judgments     []map[string]string
	brokerFailure *Failure
	brokerTimeout bool
	// ledger is the Runtime's answer to `paper-portfolio ledger`; nil keeps
	// the command unexpected, as it is for an account that never held a lot.
	ledger recoveryObject
	// lineUnit records every systemctl call but `show` that names a LINE
	// notification unit. Only a Host bundle install may make one: pausing,
	// resuming, switching or recovering Paper never touches the check, and a
	// test on this fixture proves it when it ends. A paired upgrade installs
	// a bundle, so its fixture sets bundleInstall and that proof is off; the
	// tests of the upgrade and of its recovery read lineUnit themselves.
	lineUnit      []string
	bundleInstall bool
}

const recoveryTestImage = "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

func newRecoveryFixture(t *testing.T) *recoveryFixture {
	t.Helper()
	f := &recoveryFixture{t: t, now: time.Date(2026, 10, 1, 19, 20, 0, 0, time.FixedZone("Asia/Taipei", 8*3600)), image: recoveryTestImage, invocation: "original", locks: &recoveryTestLocks{held: map[string]int{}}}
	adapterRoute(t)
	root := t.TempDir()
	var err error
	f.r, err = NewRecovery(Config{Root: root, StateDir: filepath.Join(root, "host"), Runner: recoveryTestRunner(f.run), Locks: f.locks, Now: func() time.Time { return f.now }, Emit: func(e Event) { f.events = append(f.events, e) }, ShareFile: func(string) error { return nil }})
	if err != nil {
		t.Fatal(err)
	}
	f.write("deployments/paper.current", []byte(f.image))
	f.write("paper/runtime/agent-paper-runtime-context.json", recoveryCanonical(recoveryObject{"daily_context_schema_version": 1, "mode": "paper", "status": "active", "operational_release_id": "fixture-release", "exact_image_digest": f.image, "not_before": f.now.Add(-24 * time.Hour).Format(time.RFC3339), "expires_at": f.now.Add(24 * time.Hour).Format(time.RFC3339)}))
	f.write("paper/workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json", []byte(`{"task_id":"fixture-portfolio"}`))
	f.write("paper/workspace/automation/agent-paper-broker-context.json", []byte(`{"task_id":"fixture-portfolio","trading":true}`))
	t.Cleanup(func() {
		if !f.bundleInstall && len(f.lineUnit) != 0 {
			t.Errorf("only a Host bundle install may touch the LINE check: %v", f.lineUnit)
		}
	})
	return f
}
func (f *recoveryFixture) write(path string, raw []byte) {
	f.t.Helper()
	p := filepath.Join(f.r.cfg.Root, filepath.FromSlash(path))
	if err := os.MkdirAll(filepath.Dir(p), 0700); err != nil {
		f.t.Fatal(err)
	}
	if err := os.WriteFile(p, raw, 0600); err != nil {
		f.t.Fatal(err)
	}
}
func recoveryTestObject(o any) CommandResult { return CommandResult{Stdout: recoveryCanonical(o)} }

// adapterTool is the retired bash adapter's path, kept only as the fake
// command name the orchestration tests stub at the command boundary.
const adapterTool = "/usr/local/bin/aiql-paper-tools"

// adapterRoute sends the Go-owned capabilities back through the fixture's
// command fake as the retired adapter's argument vector, so a caller's test
// keeps stubbing the capability at the command boundary. Tests of the Go
// capabilities themselves call them directly.
func adapterRoute(t *testing.T) {
	t.Helper()
	previous := hostCapability
	hostCapability = func(c *Controller, ctx context.Context, name string, args []string) (CommandResult, error) {
		result, err := c.cfg.Runner.Run(ctx, Command{Name: adapterTool, Args: append([]string{name}, args...), Timeout: 25 * time.Minute})
		if err != nil {
			return result, fail("capability_unavailable")
		}
		if result.ExitCode != 0 {
			return result, fail("capability_failed")
		}
		return result, nil
	}
	previousModel := runDecisionModel
	runDecisionModel = func(c *Controller, ctx context.Context, timeout time.Duration, operation, invocation string, args []string) (CommandResult, error) {
		env := []string{"AIQL_PAPER_OPERATION=" + operation, "AIQL_PAPER_INVOCATION=" + invocation}
		return c.cfg.Runner.Run(ctx, Command{Name: adapterTool, Args: append([]string{"run-model"}, args...), Timeout: timeout, Env: env})
	}
	t.Cleanup(func() { hostCapability, runDecisionModel = previous, previousModel })
}
func (f *recoveryFixture) run(ctx context.Context, c Command) (CommandResult, error) {
	f.calls = append(f.calls, c)
	if c.Name == "systemctl" && len(c.Args) > 0 && c.Args[0] != "show" && strings.Contains(strings.Join(c.Args, " "), "aiql-line-notify") {
		f.lineUnit = append(f.lineUnit, strings.Join(c.Args, " "))
	}
	if f.before != nil {
		f.before(c)
	}
	if f.override != nil {
		if v, ok := f.override(c); ok {
			return v, nil
		}
	}
	a := append([]string{c.Name}, c.Args...)
	text := strings.Join(a, " ")
	str := func(s string) (CommandResult, error) { return CommandResult{Stdout: []byte(s)}, nil }
	if c.Name == "systemctl" && c.Args[0] == "show" {
		blocks := []string{}
		for _, unit := range c.Args[1 : len(c.Args)-1] {
			state := "inactive"
			file := "disabled"
			job := "0"
			if strings.HasSuffix(unit, ".timer") {
				active := f.active && recoveryHas(recoveryPortfolioTimers, unit) || f.trial && recoveryHas(retiredTrialTimers, unit)
				if active {
					state, file = "active", "enabled"
				}
			} else if f.trialQueued && strings.Contains(unit, "qualified-paper-trial") {
				job = "123/start"
			}
			blocks = append(blocks, fmt.Sprintf("Id=%s\nLoadState=loaded\nUnitFileState=%s\nActiveState=%s\nJob=%s\nInvocationID=%s", unit, file, state, job, f.invocation))
		}
		return str(strings.Join(blocks, "\n\n"))
	}
	if c.Name == "systemctl" && c.Args[0] == "is-active" {
		return str("active")
	}
	if c.Name == "systemctl" && len(c.Args) == 2 && c.Args[1] == lineNotifyTimer {
		// The LINE check is no trading unit: a bundle install starting it
		// leaves the Paper timers this fixture models as they are.
		return str("")
	}
	if c.Name == "systemctl" && (c.Args[0] == "enable" || c.Args[0] == "disable") {
		f.active = c.Args[0] == "enable"
		if f.active {
			if f.changeEnable {
				f.invocation = "changed"
			}
			if f.gateTouch {
				info, e := os.Stat(f.r.gate)
				if e != nil {
					f.t.Fatal(e)
				}
				_ = os.Chtimes(f.r.gate, info.ModTime().Add(time.Second), info.ModTime().Add(time.Second))
			}
			if f.enableFail {
				return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, nil
			}
		}
		return str("")
	}
	if c.Name == "docker" && c.Args[0] == "inspect" {
		if c.Args[len(c.Args)-1] == "aiql-live" {
			return str("created")
		}
		return str("running|healthy|" + f.image)
	}
	if c.Name == "readlink" {
		return str("/opt/aiql/host-broker/releases/" + f.image[strings.LastIndex(f.image, ":")+1:])
	}
	if strings.Contains(text, " test -S ") {
		return str("")
	}
	if strings.Contains(text, "paper-portfolio status") {
		return recoveryTestObject(recoveryObject{"status": "observed", "release_id": "fixture-release", "program_sha256": strings.Repeat("b", 64), "pending_order": f.pending, "day_lane_flat": !f.dayHeld, "multi_day_held": f.multiHeld, "simulation": true, "live_effect": "none"}), nil
	}
	if strings.Contains(text, "simulation-snapshot") {
		for index, arg := range c.Args {
			if arg == "--context" && index+1 < len(c.Args) && !regexp.MustCompile(`^/opt/aiql/workspace/automation/agent-paper-observation-[a-f0-9]{24}\.json$`).MatchString(c.Args[index+1]) {
				f.t.Fatal("observation context violates real Host Broker contract", c.Args[index+1])
			}
		}
		if f.locks.Owned(filepath.Join(f.r.host, "agent-paper-safety.lock")) {
			f.t.Fatal("snapshot held safety lock")
		}
		if f.brokerTimeout {
			return CommandResult{}, context.DeadlineExceeded
		}
		if f.brokerFailure != nil {
			return CommandResult{ExitCode: 6, Stdout: recoveryCanonical(recoveryObject{"schema_version": "1", "tool": "broker", "command": "simulation-snapshot", "status": "error", "error": recoveryObject{"code": f.brokerFailure.Code, "message": "PRIVATE_SECRET", "details": f.brokerFailure.Details}}), Stderr: []byte("PRIVATE_SECRET")}, nil
		}
		output := ""
		for i, v := range c.Args {
			if v == "--output" {
				output = c.Args[i+1]
			}
		}
		path := f.r.containerPath(output)
		rows := f.rows
		if rows == nil {
			rows = []any{}
			if f.positions > 0 {
				rows = []any{map[string]any{"quantity": f.positions}}
			}
		}
		snapshot := recoveryObject{"schema_version": 1, "source_tool": "broker", "verified": true, "environment": "simulation", "simulation": true, "production_accessed": false, "test_fixture": false, "identifiers_redacted": true, "as_of": f.now.Format(time.RFC3339Nano), "current_total_contracts": f.positions, "position_count": f.positions, "positions": rows, "orders_verified": true, "order_count": f.unknown, "active_order_count": f.activeOrders, "unknown_order_count": f.unknown}
		data := recoveryObject{}
		for k, v := range snapshot {
			data[k] = v
		}
		if f.snapshotMutate != nil {
			f.snapshotMutate(snapshot, data)
		}
		raw := recoveryCanonical(snapshot)
		if err := os.WriteFile(path, raw, 0600); err != nil {
			f.t.Fatal(err)
		}
		data["artifact"] = path
		if f.artifactPath != nil {
			data["artifact"] = f.artifactPath(path)
		}
		data["sha256"] = recoveryHash(raw)
		if f.artifactSHA != "" {
			data["sha256"] = f.artifactSHA
		}
		if f.changeSnapshot {
			f.invocation = "changed"
		}
		return recoveryTestObject(recoveryObject{"schema_version": "1", "tool": "broker", "command": "simulation-snapshot", "status": "ok", "data": data}), nil
	}
	if strings.Contains(text, "paper-portfolio exchange-date") {
		return recoveryTestObject(recoveryObject{"status": "resolved", "trading_date": "2026-10-02"}), nil
	}
	if strings.Contains(text, "paper-portfolio reconcile") {
		if f.reconcileFail {
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, nil
		}
		return recoveryTestObject(recoveryObject{"status": "reconciled", "day_lane_flat": true, "multi_day_held": f.ledger != nil && f.multiHeld, "pending_order": false, "simulation": true, "live_effect": "none"}), nil
	}
	if f.ledger != nil && decisionCommand(c.Args, "paper-portfolio") == "ledger" {
		return recoveryTestObject(recoveryObject{"status": "observed", "portfolio_ledger": f.ledger, "transaction_authority": false, "simulation": true, "live_effect": "none"}), nil
	}
	if strings.Contains(text, "paper-portfolio ledger-program") {
		return recoveryTestObject(recoveryObject{"status": "not_initialized", "transaction_authority": false, "simulation": true, "live_effect": "none"}), nil
	}
	if answer, ok := multiDayLaneFixture(c.Args); strings.Contains(text, "paper-portfolio") && ok {
		return recoveryTestObject(answer), nil
	}
	if decisionCommand(c.Args, "paper-day") == "record-judgment" {
		f.judgments = append(f.judgments, judgmentArgs(c.Args))
		return recoveryTestObject(recoveryObject{"status": "recorded", "live_effect": "none"}), nil
	}
	f.t.Fatalf("unexpected command %s", text)
	return CommandResult{}, nil
}
func (f *recoveryFixture) request(mode string, changes recoveryObject) string {
	sha, err := recoveryDigest(f.r.contextPath)
	if err != nil {
		f.t.Fatal(err)
	}
	body := recoveryObject{"portfolio_recovery_schema_version": 1, "mode": mode, "release_id": "fixture-release", "context_sha256": sha, "program_sha256": strings.Repeat("b", 64), "image_digest": f.image, "issued_at": f.now.Add(-10 * time.Second).Format(time.RFC3339Nano), "expires_at": f.now.Add(5 * time.Minute).Format(time.RFC3339Nano)}
	for k, v := range changes {
		body[k] = v
	}
	return base64.RawURLEncoding.EncodeToString(recoveryCanonical(body))
}
func recoveryWantCode(t *testing.T, err error, want string) {
	t.Helper()
	var f *Failure
	if !errors.As(err, &f) || f.Code != want {
		t.Fatalf("error %v, want %s", err, want)
	}
}
func (f *recoveryFixture) assertNoToggle() {
	f.t.Helper()
	for _, c := range f.calls {
		if c.Name == "systemctl" && (c.Args[0] == "enable" || c.Args[0] == "disable") {
			f.t.Fatalf("unexpected timer mutation: %v", c.Args)
		}
	}
}
func (f *recoveryFixture) assertClean() {
	f.t.Helper()
	paths, _ := filepath.Glob(filepath.Join(f.r.paper, "workspace/automation/agent-paper-observation-*.json"))
	snapshots, _ := filepath.Glob(filepath.Join(f.r.paper, "workspace/risk/snapshots/*"))
	if len(paths)+len(snapshots) > 0 {
		f.t.Fatalf("temporary evidence remains %v %v", paths, snapshots)
	}
}

func TestRecoveryInspectAndVerifyPreserveContextAndSafetyGate(t *testing.T) {
	for _, mode := range []string{"inspect", "verify"} {
		for _, gate := range []bool{false, true} {
			t.Run(fmt.Sprint(mode, gate), func(t *testing.T) {
				f := newRecoveryFixture(t)
				old, _ := os.ReadFile(f.r.contextPath)
				broker, _ := os.ReadFile(f.r.brokerContext)
				if gate {
					f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("safety pause"))
				}
				before, _ := f.r.gateObservation()
				var result RecoveryResult
				var err error
				if mode == "inspect" {
					result, err = f.r.Inspect(context.Background())
				} else {
					result, err = f.r.Execute(context.Background(), f.request(mode, nil))
				}
				if err != nil {
					t.Fatal(err)
				}
				if result["safe_for_resume"] != !gate {
					t.Fatal(result)
				}
				after, _ := f.r.gateObservation()
				if !recoveryGateEqual(before, after) {
					t.Fatal("gate changed")
				}
				a, _ := os.ReadFile(f.r.contextPath)
				b, _ := os.ReadFile(f.r.brokerContext)
				if string(old) != string(a) || string(broker) != string(b) {
					t.Fatal("context mutated")
				}
				f.assertNoToggle()
				f.assertClean()
			})
		}
	}
}
func TestRecoveryResumeAndRollback(t *testing.T) {
	for _, tc := range []struct {
		name  string
		setup func(*recoveryFixture)
		code  string
		gate  bool
	}{{"success", func(*recoveryFixture) {}, "", false}, {"partial_enable", func(f *recoveryFixture) { f.enableFail = true }, "portfolio_timer_enable_failed", false}, {"foreign_invocation", func(f *recoveryFixture) { f.changeEnable = true }, "portfolio_service_changed", true}, {"gate_touch", func(f *recoveryFixture) { f.gateTouch = true }, "safety_gate_changed", true}} {
		t.Run(tc.name, func(t *testing.T) {
			f := newRecoveryFixture(t)
			tc.setup(f)
			result, err := f.r.Execute(context.Background(), f.request("resume", nil))
			if tc.code != "" {
				recoveryWantCode(t, err, tc.code)
				if f.active {
					t.Fatal("not rolled back")
				}
			} else {
				if err != nil || result["status"] != "portfolio_resumed" || !f.active {
					t.Fatalf("%v %v", result, err)
				}
			}
			if recoveryExists(f.r.gate) != tc.gate {
				t.Fatalf("gate existence %v want %v", recoveryExists(f.r.gate), tc.gate)
			}
			f.assertClean()
		})
	}
}
func TestRecoveryRejectsUnsafeOrDriftingStateBeforeEnable(t *testing.T) {
	cases := []struct {
		name  string
		setup func(*recoveryFixture)
		code  string
	}{{"position", func(f *recoveryFixture) { f.positions = 1 }, "broker_not_flat_or_orders_unknown"}, {"unknown_order", func(f *recoveryFixture) { f.unknown = 1 }, "broker_not_flat_or_orders_unknown"}, {"active_order", func(f *recoveryFixture) { f.activeOrders = 1 }, "broker_not_flat_or_orders_unknown"}, {"pending", func(f *recoveryFixture) { f.pending = true }, "portfolio_ledger_not_flat"}, {"held", func(f *recoveryFixture) { f.dayHeld = true }, "portfolio_ledger_not_flat"}, {"multiday", func(f *recoveryFixture) { f.multiHeld = true }, "portfolio_ledger_not_flat"}, {"new_service", func(f *recoveryFixture) { f.changeSnapshot = true }, "portfolio_service_changed"}, {"trial", func(f *recoveryFixture) { f.trial = true }, "portfolio_timers_not_paused"}, {"trial_queued", func(f *recoveryFixture) { f.trialQueued = true }, "portfolio_service_not_idle"}, {"gate", func(f *recoveryFixture) { f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("pause")) }, "recovery_gate_present"}, {"reconcile", func(f *recoveryFixture) { f.reconcileFail = true }, "canonical_reconcile_failed"}, {"active", func(f *recoveryFixture) { f.active = true }, "portfolio_timers_not_paused"}, {"repair_pending", func(f *recoveryFixture) { f.write("host/portfolio-repair.pending.json", []byte(`{}`)) }, "portfolio_repair_pending"}}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			f := newRecoveryFixture(t)
			tc.setup(f)
			_, err := f.r.Execute(context.Background(), f.request("resume", nil))
			recoveryWantCode(t, err, tc.code)
			f.assertNoToggle()
			f.assertClean()
		})
	}
}
func TestRecoverySnapshotValidationAndRedaction(t *testing.T) {
	for _, tc := range []struct {
		name   string
		mutate func(recoveryObject, recoveryObject)
		code   string
	}{{"fixture", func(s, d recoveryObject) { s["test_fixture"] = true }, "broker_snapshot_invalid"}, {"production", func(s, d recoveryObject) { d["production_accessed"] = true }, "broker_snapshot_isolation_unknown"}, {"count_type", func(s, d recoveryObject) { d["position_count"] = false }, "broker_snapshot_counts_invalid"}, {"count_mismatch", func(s, d recoveryObject) { d["position_count"] = 1 }, "broker_snapshot_counts_invalid"}, {"positions", func(s, d recoveryObject) { s["positions"] = nil }, "broker_snapshot_positions_invalid"}, {"stale", func(s, d recoveryObject) { s["as_of"] = "2026-10-01T19:00:00+08:00"; d["as_of"] = s["as_of"] }, "broker_snapshot_not_fresh"}} {
		t.Run(tc.name, func(t *testing.T) {
			f := newRecoveryFixture(t)
			f.snapshotMutate = tc.mutate
			_, err := f.r.Inspect(context.Background())
			recoveryWantCode(t, err, tc.code)
			f.assertClean()
		})
	}
	f := newRecoveryFixture(t)
	f.positions = 1
	f.rows = []any{map[string]any{"code": "TMF202610", "direction": "Sell", "quantity": 1, "price": 2345, "account": "PRIVATE_SECRET"}}
	result, err := f.r.Inspect(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	raw := recoveryCanonical(result)
	if strings.Contains(string(raw), "PRIVATE_SECRET") || result["safe_for_resume"] != false {
		t.Fatal(string(raw))
	}
	for _, v := range []any{true, math.Inf(1), math.NaN(), json.Number("99999999999999999999999999999999999999999999999999")} {
		got := recoveryPositionObservation([]any{map[string]any{"code": "PRIVATE_SECRET", "direction": "bad", "quantity": v}})
		s := string(recoveryCanonical(got))
		if strings.Contains(s, "PRIVATE") || !strings.Contains(s, `"quantity":null`) {
			t.Fatal(s)
		}
	}
	if recoveryPositionObservation([]any{map[string]any{}, map[string]any{}, map[string]any{}}) != nil {
		t.Fatal("unbounded positions")
	}
}
func TestRecoveryBrokerFailureProjectionAndNoRetry(t *testing.T) {
	for _, code := range recoveryBrokerCodes {
		t.Run(code, func(t *testing.T) {
			f := newRecoveryFixture(t)
			f.brokerFailure = &Failure{Code: code, Details: map[string]any{"failure_stage": "positions_read", "failure_kind": "timeout", "exception_type": "TimeoutError", "elapsed_ms": 12, "provider_code": 503, "message": "PRIVATE_SECRET", "account": "PRIVATE"}}
			_, err := f.r.Inspect(context.Background())
			recoveryWantCode(t, err, code)
			raw := string(recoveryCanonical(err))
			if strings.Contains(raw, "PRIVATE") || !strings.Contains(raw, "positions_read") {
				t.Fatal(raw)
			}
			if len(f.events) != 1 {
				t.Fatal(f.events)
			}
			f.assertNoToggle()
			f.assertClean()
		})
	}
	f := newRecoveryFixture(t)
	f.brokerTimeout = true
	_, err := f.r.Inspect(context.Background())
	recoveryWantCode(t, err, "broker_snapshot_failed")
	bad := recoveryFailureDetails(recoveryObject{"failure_stage": "PRIVATE", "failure_kind": nil, "exception_type": true, "elapsed_ms": json.Number("1.5"), "provider_code": json.Number("999")})
	if len(bad) != 0 {
		t.Fatal(bad)
	}
}
func TestRecoveryRequestAndFinalProofExpiry(t *testing.T) {
	for _, change := range []recoveryObject{{"expires_at": "2026-10-01T19:00:00+08:00"}, {"issued_at": "2026-10-01T20:00:00+08:00"}, {"expires_at": "2026-10-01T20:00:00+08:00"}, {"context_sha256": strings.Repeat("c", 64)}, {"extra": true}, {"portfolio_recovery_schema_version": true}} {
		f := newRecoveryFixture(t)
		_, err := f.r.Execute(context.Background(), f.request("verify", change))
		recoveryWantCode(t, err, "portfolio_recovery_request_invalid")
		f.assertNoToggle()
	}
	for _, mode := range []string{"verify", "resume"} {
		t.Run(mode, func(t *testing.T) {
			f := newRecoveryFixture(t)
			request := f.request(mode, nil)
			f.before = func(c Command) {
				if strings.Contains(strings.Join(c.Args, " "), "paper-portfolio reconcile") {
					f.now = f.now.Add(100 * time.Second)
				}
			}
			_, err := f.r.Execute(context.Background(), request)
			recoveryWantCode(t, err, "broker_snapshot_not_fresh")
			f.assertNoToggle()
		})
	}
}
func TestRecoveryGateChangesDuringObservationAndUnreadableGate(t *testing.T) {
	for _, touch := range []bool{false, true} {
		f := newRecoveryFixture(t)
		f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("pause"))
		f.before = func(c Command) {
			if strings.Contains(strings.Join(c.Args, " "), "simulation-snapshot") {
				if touch {
					info, _ := os.Stat(f.r.gate)
					_ = os.Chtimes(f.r.gate, info.ModTime().Add(time.Second), info.ModTime().Add(time.Second))
				} else {
					_ = os.WriteFile(f.r.gate, []byte("foreign"), 0600)
				}
			}
		}
		_, err := f.r.Execute(context.Background(), f.request("verify", nil))
		recoveryWantCode(t, err, "safety_gate_changed")
		f.assertNoToggle()
	}
	f := newRecoveryFixture(t)
	_ = os.MkdirAll(f.r.gate, 0700)
	_, err := f.r.Execute(context.Background(), f.request("verify", nil))
	recoveryWantCode(t, err, "safety_gate_unreadable")
	for _, c := range f.calls {
		if strings.Contains(strings.Join(c.Args, " "), "simulation-snapshot") {
			t.Fatal("queried broker before gate validation")
		}
	}
}
func TestRecoveryOwnedInterruptionAndVerification(t *testing.T) {
	f := newRecoveryFixture(t)
	binding, _, err := f.r.bindings(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if err = f.r.createGate(binding); err != nil {
		t.Fatal(err)
	}
	original, _ := os.ReadFile(f.r.gate)
	_, err = f.r.Execute(context.Background(), f.request("verify", nil))
	if err != nil {
		t.Fatal(err)
	}
	current, _ := os.ReadFile(f.r.gate)
	if string(original) != string(current) {
		t.Fatal("verify cleared owned gate")
	}
	f.active = true
	result, err := f.r.Execute(context.Background(), f.request("resume", nil))
	if err != nil || result["status"] != "portfolio_resumed" {
		t.Fatalf("%v %v", result, err)
	}
}
func TestRecoveryInputCashRequiresOwnedLockAndPreservesFutureTimers(t *testing.T) {
	f := newRecoveryFixture(t)
	_, err := f.r.InputCash(context.Background(), "2026-10-02")
	recoveryWantCode(t, err, "cash_runtime_lock_missing")
	f.active = true
	unlock, _ := f.locks.Lock(context.Background(), filepath.Join(f.r.host, "portfolio-runtime.lock"), 0)
	defer unlock()
	result, err := f.r.InputCash(context.Background(), "2026-10-02")
	if err != nil || result["cash_only_reason"] != "night_market_input_unavailable" || result["future_timers_preserved"] != true {
		t.Fatalf("%v %v", result, err)
	}
	f.assertNoToggle()
	f.assertClean()
	f.positions = 1
	_, err = f.r.InputCash(context.Background(), "2026-10-02")
	recoveryWantCode(t, err, "broker_not_flat_or_orders_unknown")
}
func TestRecoveryRuntimeCallChannelsAndFailure(t *testing.T) {
	f := newRecoveryFixture(t)
	args := []string{"poll-risk", "day", "2026-10-01", "/opt/aiql/workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json"}
	f.override = func(Command) (CommandResult, bool) {
		return CommandResult{Stdout: []byte(`{"status":"cash"}`), Stderr: []byte("a warning")}, true
	}
	result, err := f.r.RuntimeCall(context.Background(), args)
	if err != nil || string(result.Stdout) != `{"status":"cash"}` || string(result.Stderr) != "a warning" {
		t.Fatalf("%v %v", result, err)
	}
	for _, code := range recoveryBrokerCodes {
		f.override = func(Command) (CommandResult, bool) {
			return CommandResult{ExitCode: 6, Stderr: []byte("PRIVATE_SECRET broker simulation-snapshot failed: " + code)}, true
		}
		result, err = f.r.RuntimeCall(context.Background(), args)
		recoveryWantCode(t, err, code)
		if len(result.Stderr)+len(result.Stdout) != 0 {
			t.Fatal("private channels leaked")
		}
	}
	// A runtime failure the Host cannot name keeps the sanitized stderr
	// tokens on its control event (the 2026-11-10 18:54 poll-risk died on a
	// Broker read and left only an exit code), never the raw text.
	f.events = nil
	f.override = func(Command) (CommandResult, bool) {
		return CommandResult{ExitCode: 1, Stderr: []byte("portfolio poll-risk failed: broker state unknown\nShioajiTimeoutError at orders_refresh")}, true
	}
	_, err = f.r.RuntimeCall(context.Background(), args)
	recoveryWantCode(t, err, "portfolio_poll_risk_failed")
	_, err = f.r.runtime(context.Background(), "poll-risk", "--session", "day", "--trading-date", "2026-10-01")
	recoveryWantCode(t, err, "portfolio_runtime_failed")
	if len(f.events) != 2 || f.events[0].Stage != "portfolio.runtime.poll-risk" || f.events[1].Stage != "portfolio_runtime_failed" {
		t.Fatalf("two failed control events expected: %+v", f.events)
	}
	for _, event := range f.events {
		if event.Details["tool_exit_code"] != 1 {
			t.Fatalf("exit code missing: %+v", event)
		}
		tokens, _ := event.Details["stderr_tokens"].([]string)
		joined := strings.Join(tokens, " ")
		if !strings.Contains(joined, "risk") || !strings.Contains(joined, "shioajitimeouterror") || !strings.Contains(joined, "orders_refresh") {
			t.Fatalf("stderr tokens %v", tokens)
		}
	}
	// A Broker Tool relay may carry provider text; its failure keeps the
	// allowlisted fields only, never stderr tokens.
	f.events = nil
	f.override = func(Command) (CommandResult, bool) {
		return CommandResult{ExitCode: 6, Stderr: []byte("ZmFrZWJhc2U2NA account holder wangdaming")}, true
	}
	_, err = f.r.objectCommand(context.Background(), []string{"docker", "exec", "aiql-host-broker", "quant-host-tool", "broker", "simulation-snapshot"}, "broker_snapshot_failed", time.Second)
	recoveryWantCode(t, err, "broker_snapshot_failed")
	if len(f.events) != 1 || f.events[0].Details["stderr_tokens"] != nil {
		t.Fatalf("broker relay stderr must not be tokenized: %+v", f.events)
	}
}

func TestRecoveryFinalCommitRechecksExpiryEntryWindowAndIsolation(t *testing.T) {
	for _, which := range []string{"request_expiry", "entry_window", "context_expiry", "live_started", "image_drift"} {
		t.Run(which, func(t *testing.T) {
			f := newRecoveryFixture(t)
			request := f.request("resume", nil)
			f.before = func(c Command) {
				if c.Name == "systemctl" && c.Args[0] == "enable" {
					switch which {
					case "request_expiry":
						f.now = f.now.Add(6 * time.Minute)
					case "entry_window":
						f.now = time.Date(2026, 10, 2, 8, 47, 0, 0, f.now.Location())
					case "context_expiry":
						f.now = f.now.Add(48 * time.Hour)
					case "live_started":
						f.override = func(c Command) (CommandResult, bool) {
							if c.Name == "docker" && c.Args[0] == "inspect" && c.Args[len(c.Args)-1] == "aiql-live" {
								return CommandResult{Stdout: []byte("running")}, true
							}
							return CommandResult{}, false
						}
					case "image_drift":
						f.write("deployments/paper.current", []byte(strings.Replace(f.image, "aaaa", "bbbb", 1)))
					}
				}
			}
			_, err := f.r.Execute(context.Background(), request)
			if err == nil || f.active {
				t.Fatal("unsafe final commit succeeded", err)
			}
		})
	}
}

func TestRecoveryVerifyAndCashNeverHoldSafetyLockDuringNetwork(t *testing.T) {
	for _, mode := range []string{"verify", "cash"} {
		t.Run(mode, func(t *testing.T) {
			f := newRecoveryFixture(t)
			f.before = func(c Command) {
				text := strings.Join(c.Args, " ")
				if strings.Contains(text, "simulation-snapshot") || strings.Contains(text, "paper-portfolio reconcile") {
					if f.locks.Owned(filepath.Join(f.r.host, "agent-paper-safety.lock")) {
						t.Fatal("network request holds independent safety mutex")
					}
				}
			}
			var err error
			if mode == "verify" {
				_, err = f.r.Execute(context.Background(), f.request(mode, nil))
			} else {
				f.active = true
				unlock, _ := f.locks.Lock(context.Background(), filepath.Join(f.r.host, "portfolio-runtime.lock"), 0)
				defer unlock()
				_, err = f.r.InputCash(context.Background(), "2026-10-02")
			}
			if err != nil {
				t.Fatal(err)
			}
		})
	}
}

func TestRecoveryCashRejectsInterveningGateBindingAndServiceChanges(t *testing.T) {
	for _, which := range []string{"gate", "binding", "service", "stale", "wrong_session", "trial"} {
		t.Run(which, func(t *testing.T) {
			f := newRecoveryFixture(t)
			f.active = true
			unlock, _ := f.locks.Lock(context.Background(), filepath.Join(f.r.host, "portfolio-runtime.lock"), 0)
			defer unlock()
			f.before = func(c Command) {
				if strings.Contains(strings.Join(c.Args, " "), "simulation-snapshot") {
					switch which {
					case "gate":
						f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("safety"))
					case "binding":
						f.write("paper/workspace/automation/agent-paper-broker-context.json", []byte(`{"changed":true}`))
					case "service":
						f.invocation = "other"
					case "trial":
						f.trialQueued = true
					}
				}
			}
			if which == "stale" {
				f.snapshotMutate = func(s, d recoveryObject) {
					s["as_of"] = f.now.Add(-2 * time.Minute).Format(time.RFC3339)
					d["as_of"] = s["as_of"]
				}
			}
			day := "2026-10-02"
			if which == "wrong_session" {
				day = "2026-10-03"
			}
			_, err := f.r.InputCash(context.Background(), day)
			if err == nil {
				t.Fatal("accepted intervening " + which)
			}
			f.assertNoToggle()
			f.assertClean()
		})
	}
}

func TestRecoveryFailureSinkCannotMaskBrokerError(t *testing.T) {
	f := newRecoveryFixture(t)
	f.r.cfg.Emit = func(Event) { panic("sink failed") }
	f.brokerFailure = &Failure{Code: "broker_timeout"}
	_, err := f.r.Inspect(context.Background())
	recoveryWantCode(t, err, "broker_timeout")
	f.assertClean()
}

func TestRecoveryRetiredTimersMayBeAbsentButNeverActive(t *testing.T) {
	for _, active := range []bool{false, true} {
		t.Run(fmt.Sprint(active), func(t *testing.T) {
			f := newRecoveryFixture(t)
			f.override = func(c Command) (CommandResult, bool) {
				if c.Name != "systemctl" || c.Args[0] != "show" {
					return CommandResult{}, false
				}
				blocks := []string{}
				for _, name := range c.Args[1 : len(c.Args)-1] {
					state, file, load := "inactive", "disabled", "loaded"
					if strings.HasSuffix(name, ".timer") && recoveryHas(recoveryPortfolioTimers, name) && f.active {
						state, file = "active", "enabled"
					}
					if recoveryHas(recoveryLegacyTimers, name) {
						load, file = "not-found", ""
						if active {
							load, state, file = "loaded", "active", "enabled"
						}
					}
					blocks = append(blocks, fmt.Sprintf("Id=%s\nLoadState=%s\nUnitFileState=%s\nActiveState=%s\nJob=0\nInvocationID=original", name, load, file, state))
				}
				return CommandResult{Stdout: []byte(strings.Join(blocks, "\n\n"))}, true
			}
			result, err := f.r.Execute(context.Background(), f.request("resume", nil))
			if active {
				recoveryWantCode(t, err, "portfolio_timers_not_paused")
				f.assertNoToggle()
			} else if err != nil || result["status"] != "portfolio_resumed" {
				t.Fatal(result, err)
			}
		})
	}
}

// judgmentArgs maps one record-judgment command's flags to their values.
func judgmentArgs(args []string) map[string]string {
	out := map[string]string{}
	for index := 0; index < len(args); index++ {
		if !strings.HasPrefix(args[index], "--") {
			continue
		}
		if name, value, ok := strings.Cut(args[index], "="); ok {
			out[strings.TrimPrefix(name, "--")] = value
		} else if index+1 < len(args) {
			out[strings.TrimPrefix(args[index], "--")] = args[index+1]
			index++
		}
	}
	return out
}
