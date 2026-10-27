package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// inputFake answers the Runtime and Market commands a capture issues: the
// daily roots, every market sync, capture-input (which writes the pending
// snapshot the Runtime would write) and validate-input.
func inputFake(f *hostFixture, trace *[]string, snapshot recoveryObject, failing map[string]int) {
	f.exec = func(cmd Command) (CommandResult, bool) {
		text := execText(cmd)
		*trace = append(*trace, text)
		switch {
		case strings.Contains(text, " paper-day market-roots "):
			return recoveryTestObject(recoveryObject{"market_roots": []any{marketRootTMF, marketRootTXInstitute}, "available_market_roots": []any{marketRootTMF}, "daily_selection": true}), true
		case strings.Contains(text, "/tools/market/bin/market.py "):
			if exit, ok := failing[decisionArg(cmd.Args, "--product")]; ok {
				return CommandResult{ExitCode: exit, Stdout: []byte(`{"status":"error","error":{"code":"finmind_http_error","message":"PRIVATE_SECRET"}}`)}, true
			}
			return recoveryTestObject(recoveryObject{"status": "ok"}), true
		case strings.Contains(text, " paper-day capture-input "):
			if exit, ok := failing["capture"]; ok {
				return CommandResult{ExitCode: exit, Stderr: []byte("PRIVATE_TRACE")}, true
			}
			output := f.hostPath(decisionArg(cmd.Args, "--output"))
			if err := os.WriteFile(output, recoveryCanonical(snapshot), 0o600); err != nil {
				f.t.Fatal(err)
			}
			return CommandResult{}, true
		case strings.Contains(text, " paper-day validate-input "):
			if exit, ok := failing["validate"]; ok {
				return CommandResult{ExitCode: exit, Stderr: []byte("PRIVATE_TRACE")}, true
			}
			return CommandResult{}, true
		}
		return CommandResult{}, false
	}
}

func TestCaptureInputsProducesTheDailyPremarketSnapshotInTheFixedInbox(t *testing.T) {
	f, c := capabilityHost(t)
	f.marketDir(marketRootTMF)
	var trace []string
	snapshot := recoveryObject{"schema_version": 3, "cash_only_reason": "", "market_roots": []any{recoveryObject{"path": marketRootTMF, "file_count": 1}}}
	inputFake(f, &trace, snapshot, nil)
	inbox := filepath.Join(f.paper(), "workspace", "automation", "agent-paper-inbox")
	result, err := c.captureInputs(context.Background(), "premarket", decisionContextPath, inbox)
	if err != nil || result["status"] != "agent_paper_input_ready" || result["trading_date"] != "2026-10-23" || result["phase"] != "premarket" {
		t.Fatalf("result=%v err=%v", result, err)
	}
	target := filepath.Join(inbox, "2026-10-23", "premarket.input.json")
	info, err := os.Stat(target)
	if err != nil || info.Mode().Perm() != 0o440 {
		t.Fatalf("published input: %v %v", info, err)
	}
	if _, err := os.Lstat(target + ".pending"); !os.IsNotExist(err) {
		t.Fatal("pending snapshot left behind")
	}
	if matches, _ := filepath.Glob(filepath.Join(f.paper(), "exports", "agent-paper-inputs", "market-data-*")); len(matches) != 0 {
		t.Fatal("market bundle left behind", matches)
	}
	owned := false
	for _, record := range f.chowns {
		if record.path == target+".pending" && record.uid == runtimeImageUID && record.gid == runtimeImageUID {
			owned = true
		}
	}
	if !owned {
		t.Fatalf("snapshot not handed to the Runtime user: %v", f.chowns)
	}
	// Roots, then the candidate-isolated sync of each root, the capture with
	// the fingerprint and the failed root, then the validation of the pending
	// snapshot, all inside the Paper container.
	joined := strings.Join(trace, "\n")
	capture := ""
	for _, call := range trace {
		if strings.Contains(call, " capture-input ") {
			capture = call
		}
	}
	if !strings.Contains(capture, " paper-day capture-input --environment paper --db /var/lib/aiql/runtime.sqlite3 --repository-root /opt/aiql --task-context /var/lib/aiql/agent-paper-runtime-context.json --phase premarket --market-bundle-sha256 ") || !strings.HasSuffix(capture, " --output /opt/aiql/workspace/automation/agent-paper-inbox/2026-10-23/premarket.input.json.pending --failed-market-roots "+marketRootTXInstitute) {
		t.Fatalf("capture: %s", capture)
	}
	if strings.Contains(capture, "--cash-only-reason") || strings.Contains(capture, "--preserve-broker-context") {
		t.Fatalf("premarket capture carried intraday or cash flags: %s", capture)
	}
	if !(strings.Index(joined, "market-roots") < strings.Index(joined, "data ensure --dataset futures-daily --product TMF --start 2024-07-29 --end 2026-10-22") && strings.Index(joined, "data ensure") < strings.Index(joined, "capture-input") && strings.Index(joined, "capture-input") < strings.Index(joined, "validate-input --repository-root /opt/aiql --input-snapshot /opt/aiql/workspace/automation/agent-paper-inbox/2026-10-23/premarket.input.json.pending --task-context /var/lib/aiql/agent-paper-runtime-context.json")) {
		t.Fatalf("order: %v", trace)
	}
	if !f.diagnosticsContain("premarket capture market-bundle 2026-10-23 2026-10-22 2026-10-22 succeeded 0 current") {
		t.Fatalf("diagnostics=%v", f.diagnosticLines())
	}
	f.assertNoPrivateOutput()
}

// A market command the runner lost may still be writing its root inside the
// Paper container: the daily capture stops before capture-input and publishes
// nothing, and the capability is reported unavailable, never as a cash input.
func TestCaptureInputsStopsBeforeCapturingBesideALostSync(t *testing.T) {
	f, c := capabilityHost(t)
	f.marketDir(marketRootTMF)
	var trace []string
	inputFake(f, &trace, recoveryObject{"schema_version": 3, "cash_only_reason": "", "market_roots": []any{recoveryObject{"path": marketRootTMF, "file_count": 1}}}, nil)
	f.lose = func(text string) bool { return strings.Contains(text, "--dataset institutional-derivatives") }
	inbox := filepath.Join(f.paper(), "workspace", "automation", "agent-paper-inbox")
	if _, err := c.captureInputs(context.Background(), "premarket", decisionContextPath, inbox); err == nil || PublicError(err, nil).Code != "paper_input_market_sync_failed" || !c.commandLost {
		t.Fatalf("err=%v lost=%v", err, c.commandLost)
	}
	for _, call := range trace {
		if strings.Contains(call, "capture-input") {
			t.Fatalf("captured beside a lost sync: %v", trace)
		}
	}
	if matches, _ := filepath.Glob(filepath.Join(inbox, "*", "premarket.input.json*")); len(matches) != 0 {
		t.Fatal("published beside a lost sync", matches)
	}
	if _, err := c.capability(context.Background(), "prepare-input", 4*time.Minute, "premarket", decisionContextPath, inbox); err == nil || PublicError(err, nil).Code != "capability_unavailable" {
		t.Fatalf("capability: %v", err)
	}
}

// A capability that finished after one of its container commands was lost is
// not trusted, whatever it returned.
func TestGoCapabilityDistrustsASuccessAfterALostCommand(t *testing.T) {
	_, c := capabilityHost(t)
	previous := hostCapability
	hostCapability = func(c *Controller, ctx context.Context, name string, args []string) (CommandResult, error) {
		c.commandLost = true
		return CommandResult{Stdout: []byte(`{"status":"ok"}`)}, nil
	}
	t.Cleanup(func() { hostCapability = previous })
	result, err := c.capability(context.Background(), "rehearse-night", time.Minute, "2026-10-22")
	if err == nil || PublicError(err, nil).Code != "capability_unavailable" || result.ExitCode != 1 || !c.commandLost {
		t.Fatalf("result=%v err=%v", result, err)
	}
}

func TestCaptureInputsIntradayReusesTheFingerprintAndBindsThePremarketDecision(t *testing.T) {
	f, c := capabilityHost(t)
	f.marketDir(marketRootTMF)
	var trace []string
	inputFake(f, &trace, recoveryObject{"schema_version": 3, "market_roots": []any{recoveryObject{"path": marketRootTMF, "file_count": 1}}}, nil)
	inbox := filepath.Join(f.paper(), "workspace", "automation", "agent-paper-inbox")
	if _, err := c.captureInputs(context.Background(), "intraday", decisionContextPath, inbox); err != nil {
		t.Fatal(err)
	}
	joined := strings.Join(trace, "\n")
	if strings.Contains(joined, "market.py") {
		t.Fatalf("intraday refreshed market data: %v", trace)
	}
	if !strings.Contains(joined, " market-roots --repository-root /opt/aiql --task-context /var/lib/aiql/agent-paper-runtime-context.json --environment paper --db /var/lib/aiql/runtime.sqlite3 --phase intraday --decision /opt/aiql/workspace/automation/agent-paper-inbox/2026-10-23/premarket.json") {
		t.Fatalf("intraday roots not bound to the premarket decision: %v", trace)
	}
	if !strings.Contains(joined, " --phase intraday --market-bundle-sha256 ") || !strings.Contains(joined, " --output /opt/aiql/workspace/automation/agent-paper-inbox/2026-10-23/intraday.input.json.pending --preserve-broker-context --decision /opt/aiql/workspace/automation/agent-paper-inbox/2026-10-23/premarket.json") {
		t.Fatalf("intraday capture: %v", trace)
	}
	if _, err := os.Stat(filepath.Join(inbox, "2026-10-23", "intraday.input.json")); err != nil {
		t.Fatal(err)
	}
}

func TestCaptureInputsValidatesAnExistingInputAndFailsClosedOnEveryOtherPath(t *testing.T) {
	f, c := capabilityHost(t)
	f.marketDir(marketRootTMF)
	var trace []string
	inputFake(f, &trace, recoveryObject{"schema_version": 3, "market_roots": []any{}}, nil)
	inbox := filepath.Join(f.paper(), "workspace", "automation", "agent-paper-inbox")
	existing := filepath.Join(inbox, "2026-10-23", "premarket.input.json")
	if err := os.MkdirAll(filepath.Dir(existing), 0o770); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(existing, []byte(`{"schema_version":3}`), 0o440); err != nil {
		t.Fatal(err)
	}
	result, err := c.captureInputs(context.Background(), "premarket", decisionContextPath, inbox)
	if err != nil || result["existing"] != true || len(trace) != 2 || !strings.Contains(trace[1], " validate-input --repository-root /opt/aiql --input-snapshot /opt/aiql/workspace/automation/agent-paper-inbox/2026-10-23/premarket.input.json --task-context /var/lib/aiql/agent-paper-runtime-context.json") {
		t.Fatalf("result=%v err=%v trace=%v", result, err, trace)
	}
	if err := os.Remove(existing); err != nil {
		t.Fatal(err)
	}
	// Only the two fixed inboxes and the two fixed Context paths are accepted.
	for _, tc := range []struct{ phase, contextPath, inbox, code string }{
		{"premarket", decisionContextPath, filepath.Join(f.root, "elsewhere"), "paper_input_inbox_invalid"},
		{"premarket", decisionContextPath, filepath.Join(f.paper(), "workspace", "automation", "foreign-inbox"), "paper_input_inbox_invalid"},
		{"premarket", "/var/lib/aiql/other-context.json", inbox, "paper_input_context_invalid"},
		{"session", decisionContextPath, inbox, "paper_input_phase_invalid"},
	} {
		if _, err := c.captureInputs(context.Background(), tc.phase, tc.contextPath, tc.inbox); err == nil || PublicError(err, nil).Code != tc.code {
			t.Fatalf("%v: %v", tc, err)
		}
	}
	// A failed capture records the stage and publishes nothing.
	trace = nil
	inputFake(f, &trace, recoveryObject{}, map[string]int{"capture": 7})
	if _, err := c.captureInputs(context.Background(), "premarket", decisionContextPath, inbox); err == nil || PublicError(err, nil).Code != "paper_input_capture_failed" {
		t.Fatalf("err=%v", err)
	}
	if _, err := os.Lstat(existing); !os.IsNotExist(err) {
		t.Fatal("failed capture published an input")
	}
	if !f.diagnosticsContain("premarket capture market-bundle 2026-10-23 2026-10-22 2026-10-22 failed 7 current") {
		t.Fatalf("diagnostics=%v", f.diagnosticLines())
	}
	// A snapshot the Runtime itself turned into cash for unusable evidence is
	// recorded as a failed validation stage, not as a successful capture.
	trace, f.diagnostics = nil, nil
	inputFake(f, &trace, recoveryObject{"schema_version": 3, "cash_only_reason": "market_data_unavailable", "market_roots": []any{}}, nil)
	if _, err := c.captureInputs(context.Background(), "premarket", decisionContextPath, inbox); err != nil {
		t.Fatal(err)
	}
	if !f.diagnosticsContain("premarket validation market-bundle 2026-10-23 2026-10-22 2026-10-22 failed 1 current") || f.diagnosticsContain("premarket capture market-bundle 2026-10-23 2026-10-22 2026-10-22 succeeded") {
		t.Fatalf("diagnostics=%v", f.diagnosticLines())
	}
	_ = os.Remove(existing)
	// The legacy Context has no cash path: a failed sync stops the capture.
	f.writeContext(recoveryObject{"context_schema_version": 3, "operational_release_id": "fixture-release"})
	trace = nil
	inputFake(f, &trace, recoveryObject{}, map[string]int{"TMF": 6})
	if _, err := c.captureInputs(context.Background(), "premarket", decisionContextPath, inbox); err == nil || PublicError(err, nil).Code != "paper_input_market_sync_failed" || strings.Contains(strings.Join(trace, "\n"), "capture-input") {
		t.Fatalf("err=%v trace=%v", err, trace)
	}
	f.assertNoPrivateOutput()
}
