package runtime_test

import (
	"bytes"
	"encoding/json"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	goruntime "runtime"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/paperentry"
	traderuntime "github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

var (
	cliBinary string
	repoRoot  string
)

const cliTestSHA = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

func TestMain(m *testing.M) {
	var err error
	repoRoot, err = findRepositoryRoot()
	if err != nil {
		panic(err)
	}
	directory, err := os.MkdirTemp("", "quant-runtime-cli-")
	if err != nil {
		panic(err)
	}
	cliBinary = filepath.Join(directory, "quant-runtime.exe")
	goExecutable := filepath.Join(goruntime.GOROOT(), "bin", "go.exe")
	command := exec.Command(goExecutable, "build", "-o", cliBinary, "./cmd/quant-runtime")
	command.Dir = repoRoot
	if output, err := command.CombinedOutput(); err != nil {
		panic(string(output))
	}
	code := m.Run()
	_ = os.RemoveAll(directory)
	os.Exit(code)
}

func TestCLIApprovedAndRiskRejectedProtocol(t *testing.T) {
	approved := writeFixture(t, fixture("day-cycle", "day", false, []map[string]any{{"strategy_id": "alpha", "strategy_version": "1", "direction": 1}}, true, 1))
	output := filepath.Join(t.TempDir(), "approved.json")
	stdout, stderr, code := runCLI(t, "run", "--input", approved, "--output", output)
	if code != 0 || len(stderr) != 0 {
		t.Fatalf("approved code=%d stderr=%q", code, stderr)
	}
	envelope := decodeOnlyJSON(t, stdout)
	if envelope["tool"] != "quant-runtime" || envelope["command"] != "run" || envelope["run_id"] != "day-cycle" || envelope["status"] != "ok" {
		t.Fatalf("envelope=%#v", envelope)
	}
	assertEnvelopeEvidence(t, envelope, false)

	rejected := writeFixture(t, fixture("cross-cycle", "cross_midnight", false, []map[string]any{{"strategy_id": "alpha", "strategy_version": "1", "direction": -1}}, false, -1))
	stdout, _, code = runCLI(t, "run", "--input", rejected, "--output", filepath.Join(t.TempDir(), "rejected.json"))
	if code != 5 {
		t.Fatalf("risk rejection exit=%d", code)
	}
	rejectedEnvelope := decodeOnlyJSON(t, stdout)
	if got := rejectedEnvelope["status"]; got != "rejected" {
		t.Fatalf("status=%v", got)
	}
	assertEnvelopeEvidence(t, rejectedEnvelope, false)
}

func TestCLIRejectsUnknownJSONArgumentsAndOutputPath(t *testing.T) {
	unknown := writeFixture(t, []byte(`{"cycle_id":"x","unknown":true}`))
	stdout, _, code := runCLI(t, "run", "--input", unknown, "--output", filepath.Join(t.TempDir(), "unknown.json"))
	if code != 2 {
		t.Fatalf("unknown JSON exit=%d", code)
	}
	unknownEnvelope := decodeOnlyJSON(t, stdout)
	if got := unknownEnvelope["status"]; got != "invalid" {
		t.Fatalf("status=%v", got)
	}
	if len(unknownEnvelope["evidence"].([]any)) != 0 {
		t.Fatalf("invalid evidence=%#v", unknownEnvelope)
	}

	stdout, _, code = runCLI(t, "run", "--unknown")
	if code != 2 {
		t.Fatalf("unknown args exit=%d", code)
	}
	invalidEnvelope := decodeOnlyJSON(t, stdout)
	if invalidEnvelope["run_id"] == "" {
		t.Fatalf("unsafe run id: %#v", invalidEnvelope)
	}
	if _, err := time.Parse(time.RFC3339, invalidEnvelope["timestamp"].(string)); err != nil {
		t.Fatalf("unsafe timestamp: %v", err)
	}
	stdout, _, code = runCLI(t, "run", "--unknown")
	if code != 2 {
		t.Fatalf("second invalid args exit=%d", code)
	}
	secondInvalid := decodeOnlyJSON(t, stdout)
	if secondInvalid["run_id"] == "" || secondInvalid["run_id"] == invalidEnvelope["run_id"] {
		t.Fatalf("invalid run ids are not unique: %#v %#v", invalidEnvelope, secondInvalid)
	}

	valid := writeFixture(t, fixture("path-cycle", "day", false, []map[string]any{{"strategy_id": "alpha", "strategy_version": "1", "direction": 1}}, true, 1))
	stdout, _, code = runCLI(t, "run", "--input", valid, "--output", filepath.Join(repoRoot, "not-allowed-artifact.json"))
	if code != 2 {
		t.Fatalf("output rejection exit=%d", code)
	}
	decodeOnlyJSON(t, stdout)
}

func TestCLIStrictReconciliationFixtureAndFailureData(t *testing.T) {
	base := fixture("strict-cycle", "day", false, []map[string]any{{"strategy_id": "alpha", "strategy_version": "1", "direction": 1}}, true, 1)
	for _, mutate := range []func(map[string]any){
		func(value map[string]any) { delete(value, "simulated_reconciliation") },
		func(value map[string]any) { value["simulated_reconciliation"].(map[string]any)["unknown"] = true },
	} {
		value := fixtureObject(t, base)
		mutate(value)
		encoded, _ := json.Marshal(value)
		stdout, _, code := runCLI(t, "run", "--input", writeFixture(t, encoded), "--output", filepath.Join(t.TempDir(), "strict.json"))
		if code != 2 {
			t.Fatalf("strict fixture exit=%d", code)
		}
		decodeOnlyJSON(t, stdout)
	}
	stdout, _, code := runCLI(t, "run", "--input", writeFixture(t, append(base, []byte(" {}")...)), "--output", filepath.Join(t.TempDir(), "trailing.json"))
	if code != 2 {
		t.Fatalf("trailing JSON exit=%d", code)
	}
	decodeOnlyJSON(t, stdout)

	path := filepath.Join(t.TempDir(), "conflict.json")
	first := writeFixture(t, fixture("first", "night", true, nil, false, 0))
	_, _, code = runCLI(t, "run", "--input", first, "--output", path)
	if code != 0 {
		t.Fatal(code)
	}
	second := writeFixture(t, fixture("second", "night", true, nil, false, 0))
	stdout, _, code = runCLI(t, "run", "--input", second, "--output", path)
	if code != 6 {
		t.Fatalf("conflict exit=%d", code)
	}
	data := decodeOnlyJSON(t, stdout)["data"].(map[string]any)
	if data["governance_pending"] != true || data["cycle"].(map[string]any)["state"] != "reconciled" {
		t.Fatalf("failure data=%#v", data)
	}
}

func TestCLIImmutableReplayAndConflict(t *testing.T) {
	path := filepath.Join(t.TempDir(), "immutable.json")
	first := writeFixture(t, fixture("immutable-cycle", "night", true, nil, false, 0))
	for attempt := 0; attempt < 2; attempt++ {
		stdout, _, code := runCLI(t, "run", "--input", first, "--output", path)
		if code != 0 {
			t.Fatalf("replay %d exit=%d stdout=%s", attempt, code, stdout)
		}
		envelope := decodeOnlyJSON(t, stdout)
		assertEnvelopeEvidence(t, envelope, attempt == 1)
	}
	conflict := writeFixture(t, fixture("different-cycle", "night", true, nil, false, 0))
	stdout, _, code := runCLI(t, "run", "--input", conflict, "--output", path)
	if code != 6 {
		t.Fatalf("conflict exit=%d stdout=%s", code, stdout)
	}
	conflictEnvelope := decodeOnlyJSON(t, stdout)
	if len(conflictEnvelope["evidence"].([]any)) != 0 {
		t.Fatalf("runtime failure evidence=%#v", conflictEnvelope)
	}
}

func assertEnvelopeEvidence(t *testing.T, envelope map[string]any, replayed bool) {
	t.Helper()
	evidence := envelope["evidence"].([]any)
	if len(evidence) != 1 {
		t.Fatalf("evidence=%#v", envelope)
	}
	entry := evidence[0].(map[string]any)
	data := envelope["data"].(map[string]any)
	inner := data["evidence"].(map[string]any)
	if entry["path"] != inner["path"] || entry["sha256"] != inner["sha256"] || entry["replayed"] != replayed || inner["replayed"] != replayed {
		t.Fatalf("top-level/data evidence differ: %#v %#v", entry, inner)
	}
}

func runCLI(t *testing.T, arguments ...string) ([]byte, []byte, int) {
	t.Helper()
	command := exec.Command(cliBinary, arguments...)
	command.Dir = repoRoot
	var stdout, stderr bytes.Buffer
	command.Stdout, command.Stderr = &stdout, &stderr
	err := command.Run()
	if err == nil {
		return stdout.Bytes(), stderr.Bytes(), 0
	}
	if exited, ok := err.(*exec.ExitError); ok {
		return stdout.Bytes(), stderr.Bytes(), exited.ExitCode()
	}
	t.Fatalf("CLI did not start: %v", err)
	return nil, nil, -1
}

func runCLIInDirectory(t *testing.T, directory string, arguments ...string) ([]byte, []byte, int) {
	t.Helper()
	command := exec.Command(cliBinary, arguments...)
	command.Dir = directory
	var stdout, stderr bytes.Buffer
	command.Stdout, command.Stderr = &stdout, &stderr
	err := command.Run()
	if err == nil {
		return stdout.Bytes(), stderr.Bytes(), 0
	}
	if exited, ok := err.(*exec.ExitError); ok {
		return stdout.Bytes(), stderr.Bytes(), exited.ExitCode()
	}
	t.Fatalf("CLI did not start in fixture root: %v", err)
	return nil, nil, -1
}

func dailyPaperCashInput(t *testing.T, cycleID string) paperentry.DailyInput {
	t.Helper()
	at := time.Date(2026, 8, 12, 8, 46, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	contextValue := papercontract.TaskContext{SchemaVersion: 3, ContextID: "paper-context", Version: "1.0.0", TaskID: cycleID, Mode: "paper", Status: "active", Product: "TMF", Products: []string{"TMF"}, AsOf: "2026-08-12", ExecutionSession: "day", MaximumTotalContracts: 1}
	regime := papercontract.MarketRegime{SchemaVersion: 1, RegimeID: cycleID + "-regime", AsOf: "2026-08-12", Product: "TMF", Session: "day", Direction: "Sideway", Volatility: "Normal", Confidence: 1, FinalDecider: "Market Agent", Evidence: []papercontract.Evidence{{Type: "market_agent_regime", Path: "memory://regime", SHA256: cliTestSHA}}}
	contextDigest, err := papercontract.Digest(contextValue)
	if err != nil {
		t.Fatal(err)
	}
	regimeDigest, err := papercontract.Digest(regime)
	if err != nil {
		t.Fatal(err)
	}
	return paperentry.DailyInput{SchemaVersion: 1, CycleID: cycleID, At: at, Context: contextValue, ContextSHA256: contextDigest, Regime: regime, RegimeSHA256: regimeDigest, Contract: papercontract.Contract{Product: "TMF", Session: "day", Frequency: "daily"}, AgentDecision: &traderuntime.PortfolioDecision{Decision: "cash", Rationale: "No eligible Paper candidate; remain cash."}}
}

func writeDailyPaperFakeRepository(t *testing.T, root string) {
	t.Helper()
	migrationsSource := filepath.Join(repoRoot, "tools", "ops", "migrations")
	migrationsTarget := filepath.Join(root, "tools", "ops", "migrations")
	entries, err := os.ReadDir(migrationsSource)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(migrationsTarget, 0o755); err != nil {
		t.Fatal(err)
	}
	for _, entry := range entries {
		if entry.IsDir() {
			continue
		}
		content, err := os.ReadFile(filepath.Join(migrationsSource, entry.Name()))
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(migrationsTarget, entry.Name()), content, 0o600); err != nil {
			t.Fatal(err)
		}
	}
	for _, relative := range []string{"tools/market/bin/market.py", "tools/strategy/bin/strategy.py"} {
		path := filepath.Join(root, filepath.FromSlash(relative))
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte(dailyPaperToolScript(relative)), 0o700); err != nil {
			t.Fatal(err)
		}
	}
}

func dailyPaperToolScript(relative string) string {
	if strings.Contains(relative, "market") {
		return `import json
print(json.dumps({"schema_version":"1","tool":"market","command":"summary","run_id":"fixture-market","timestamp":"2026-08-12T08:46:00+08:00","status":"ok","data":{"product":"TMF","date":"2026-08-12","requested_session":"day","source_latest_date":"2026-08-12","latest_incomplete_session_skipped":False,"session_complete":True,"session_completed_at":"2026-08-12T13:45:00+08:00","timezone":"Asia/Taipei","front_contract":"TMF202609","front_contract_selection":"fixture","sessions":{"position":{"open":1.0,"high":1.0,"low":1.0,"close":1.0,"volume":0.0,"settlement_price":1.0,"open_interest":0.0}},"operational_session_evidence_used":False},"evidence":[{"type":"market_summary","path":"memory://market","sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}],"warnings":[],"error":None}))`
	}
	return `import json
print(json.dumps({"schema_version":"1","tool":"strategy","command":"list","run_id":"fixture-strategy","timestamp":"2026-08-12T08:46:00+08:00","status":"ok","data":{"count":0,"strategies":[]},"evidence":[],"warnings":[],"error":None}))`
}

func decodeOnlyJSON(t *testing.T, value []byte) map[string]any {
	t.Helper()
	decoder := json.NewDecoder(bytes.NewReader(value))
	var decoded map[string]any
	if err := decoder.Decode(&decoded); err != nil {
		t.Fatalf("stdout is not JSON: %q (%v)", value, err)
	}
	var trailing any
	if err := decoder.Decode(&trailing); err != io.EOF {
		t.Fatalf("stdout contains trailing data: %q", value)
	}
	return decoded
}

func writeFixture(t *testing.T, value []byte) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "fixture.json")
	if err := os.WriteFile(path, value, 0o600); err != nil {
		t.Fatal(err)
	}
	return path
}

func fixture(cycleID, session string, noTrade bool, signals []map[string]any, allowed bool, fill int) []byte {
	max := 1
	allocations := []map[string]any{{"strategy_id": "alpha", "strategy_version": "1", "weight_bps": 10000}}
	if noTrade {
		max, allocations = 0, []map[string]any{}
	}
	if signals == nil {
		signals = []map[string]any{}
	}
	value := map[string]any{
		"cycle_id": cycleID, "at": "2026-08-10T23:30:00+08:00",
		"policy_lease": map[string]any{"schema_version": 1, "lease_id": "cli-lease-" + cycleID, "lease_version": "1", "issued_at": "2026-08-10T00:00:00+08:00", "expires_at": "2026-08-11T00:00:00+08:00", "session": session, "strategy_allocations": allocations, "risk_budget": map[string]any{"max_contracts": max}, "no_trade": noTrade, "invalidation_conditions": []map[string]any{{"code": "offline", "description": "test"}}},
		"market":       map[string]any{"frame_id": "frame-" + session, "session": session}, "strategy_signals": signals,
		"risk_decision":            map[string]any{"allowed": allowed, "reason_code": "offline_test"},
		"simulated_receipt":        map[string]any{"order_id": "order-" + cycleID, "target": fill, "filled_contracts": fill, "reason_code": "offline_fill"},
		"simulated_reconciliation": map[string]any{"actual_position": reconciliationPosition(noTrade, allowed, fill), "reconciled": true, "reason_code": "offline_reconciled"},
	}
	encoded, _ := json.Marshal(value)
	return encoded
}

func fixtureObject(t *testing.T, encoded []byte) map[string]any {
	t.Helper()
	var value map[string]any
	if err := json.Unmarshal(encoded, &value); err != nil {
		t.Fatal(err)
	}
	return value
}

func reconciliationPosition(noTrade, allowed bool, fill int) int {
	if noTrade || !allowed {
		return 0
	}
	return fill
}

func findRepositoryRoot() (string, error) {
	directory, err := os.Getwd()
	if err != nil {
		return "", err
	}
	for {
		if _, err := os.Stat(filepath.Join(directory, "go.mod")); err == nil {
			return directory, nil
		}
		parent := filepath.Dir(directory)
		if parent == directory {
			return "", os.ErrNotExist
		}
		directory = parent
	}
}

func TestCLIOutputIsOneJSONValue(t *testing.T) {
	fixturePath := writeFixture(t, fixture("json-cycle", "day", false, []map[string]any{{"strategy_id": "alpha", "strategy_version": "1", "direction": 1}}, true, 1))
	stdout, _, code := runCLI(t, "run", "--input", fixturePath, "--output", filepath.Join(t.TempDir(), "json.json"))
	if code != 0 || strings.Contains(string(stdout), "\n") {
		t.Fatalf("code=%d stdout=%q", code, stdout)
	}
	decodeOnlyJSON(t, stdout)
}

func TestCLIRunPaperRejectsLegacyManifest(t *testing.T) {
	legacy := writeFixture(t, []byte(`{"cycle_id":"legacy","portfolio_decision":{"decision":"cash","rationale":"old path"},"policy_lease":{}}`))
	stdout, stderr, code := runCLI(t, "run-paper", "--input", legacy, "--db", filepath.Join(t.TempDir(), "legacy.sqlite3"))
	if code != 2 || len(stderr) == 0 {
		t.Fatalf("code=%d stderr=%q stdout=%s", code, stderr, stdout)
	}
	envelope := decodeOnlyJSON(t, stdout)
	if envelope["command"] != "run-paper" || envelope["status"] != "invalid" || envelope["error"].(map[string]any)["code"] != "legacy_manifest_disabled" {
		t.Fatalf("envelope=%#v", envelope)
	}
}

func TestCLIDailyPaperProductionEntryCompletesCashAndReview(t *testing.T) {
	root := t.TempDir()
	writeDailyPaperFakeRepository(t, root)
	input := dailyPaperCashInput(t, "cli-daily-cash")
	inputPath := filepath.Join(root, "workspace", "paper-daily.json")
	dbPath := filepath.Join(root, "workspace", "runtime", "paper.sqlite3")
	if err := os.MkdirAll(filepath.Dir(inputPath), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Dir(dbPath), 0o755); err != nil {
		t.Fatal(err)
	}
	encoded, err := json.Marshal(input)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(inputPath, encoded, 0o600); err != nil {
		t.Fatal(err)
	}

	stdout, stderr, code := runCLIInDirectory(t, root, "run-paper-daily", "--input", "workspace/paper-daily.json", "--db", "workspace/runtime/paper.sqlite3")
	if code != 0 || len(stderr) != 0 {
		t.Fatalf("daily code=%d stderr=%q stdout=%s", code, stderr, stdout)
	}
	daily := decodeOnlyJSON(t, stdout)
	if daily["tool"] != "paper" || daily["command"] != "daily" || daily["status"] != "ok" {
		t.Fatalf("daily envelope=%#v", daily)
	}

	stdout, stderr, code = runCLIInDirectory(t, root, "review-paper", "--cycle-id", input.CycleID, "--db", "workspace/runtime/paper.sqlite3")
	if code != 0 || len(stderr) != 0 {
		t.Fatalf("review code=%d stderr=%q stdout=%s", code, stderr, stdout)
	}
	review := decodeOnlyJSON(t, stdout)
	data := review["data"].(map[string]any)
	if data["broker_event_count"] != float64(0) || data["final_position"] != float64(0) || data["final_reconciled"] != true {
		t.Fatalf("review data=%#v", data)
	}
	runtimeData := data["runtime"].(map[string]any)
	if runtimeData["outcome"] != "no_trade" || runtimeData["portfolio_decision"].(map[string]any)["decision"] != "cash" {
		t.Fatalf("runtime=%#v", runtimeData)
	}
}

func TestCLIIntegratedManifestIsStrict(t *testing.T) {
	manifest := integratedFixture(t, "strict-integrated", "day", false, []map[string]string{{
		"id": "alpha", "version": "1", "definition_path": "strategies/library/alpha/1.yaml", "config_path": "workspace/research/cycles/research-20260730-nightly/tmf-sideway-high-price-shock-baseline.yaml",
	}})
	for _, mutate := range []func(map[string]any){
		func(value map[string]any) { value["unknown"] = true },
		func(value map[string]any) { delete(value, "product") },
		func(value map[string]any) { value["product"] = 1 },
		func(value map[string]any) { value["strategy_configurations"] = []any{} },
	} {
		value := fixtureObject(t, manifest)
		mutate(value)
		encoded, _ := json.Marshal(value)
		stdout, _, code := runCLI(t, "run-integrated", "--input", writeFixture(t, encoded), "--output", filepath.Join(t.TempDir(), "strict.json"))
		if code != 2 {
			t.Fatalf("strict manifest exit=%d stdout=%s", code, stdout)
		}
		envelope := decodeOnlyJSON(t, stdout)
		if envelope["command"] != "run-integrated" || envelope["status"] != "invalid" {
			t.Fatalf("invalid integrated envelope=%#v", envelope)
		}
	}
	stdout, _, code := runCLI(t, "run-integrated", "--input", writeFixture(t, append(manifest, []byte(" {}")...)), "--output", filepath.Join(t.TempDir(), "trailing.json"))
	if code != 2 {
		t.Fatalf("trailing manifest exit=%d stdout=%s", code, stdout)
	}
	decodeOnlyJSON(t, stdout)
}

func TestCLIIntegratedRejectsInvalidRequiredTextAtManifestBoundary(t *testing.T) {
	base := integratedFixture(t, "semantic-integrated", "cross_midnight", true, nil)
	for _, scenario := range []struct {
		name   string
		mutate func(map[string]any)
	}{
		{"empty cycle id", func(value map[string]any) { value["cycle_id"] = "" }},
		{"blank cycle id", func(value map[string]any) { value["cycle_id"] = " \t" }},
		{"leading cycle id whitespace", func(value map[string]any) { value["cycle_id"] = " semantic-integrated" }},
		{"trailing cycle id whitespace", func(value map[string]any) { value["cycle_id"] = "semantic-integrated " }},
		{"blank risk reason", func(value map[string]any) {
			value["replay"].(map[string]any)["risk_decision"].(map[string]any)["reason_code"] = " "
		}},
		{"blank receipt order id", func(value map[string]any) {
			value["replay"].(map[string]any)["simulated_receipt"].(map[string]any)["order_id"] = "\t"
		}},
		{"trailing receipt reason whitespace", func(value map[string]any) {
			value["replay"].(map[string]any)["simulated_receipt"].(map[string]any)["reason_code"] = "offline_fill "
		}},
		{"blank reconciliation reason", func(value map[string]any) {
			value["replay"].(map[string]any)["simulated_reconciliation"].(map[string]any)["reason_code"] = ""
		}},
	} {
		t.Run(scenario.name, func(t *testing.T) {
			value := fixtureObject(t, base)
			scenario.mutate(value)
			encoded, err := json.Marshal(value)
			if err != nil {
				t.Fatal(err)
			}
			assertIntegratedUsageError(t, encoded)
		})
	}
}

func TestCLIIntegratedRejectsTXOutsideOperatingScope(t *testing.T) {
	value := fixtureObject(t, integratedFixture(t, "tx-integrated", "cross_midnight", true, nil))
	value["product"] = "TX"
	encoded, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	assertIntegratedUsageError(t, encoded)
}

func TestCLIIntegratedCrossMidnightOfflineContract(t *testing.T) {
	stdout, stderr, code := runCLI(t, "run-integrated", "--input", writeFixture(t, integratedFixture(t, "cross-integrated", "cross_midnight", true, nil)), "--output", filepath.Join(t.TempDir(), "cross.json"))
	if code != 0 || len(stderr) != 0 {
		t.Fatalf("cross contract code=%d stderr=%q stdout=%s", code, stderr, stdout)
	}
	envelope := decodeOnlyJSON(t, stdout)
	data := envelope["data"].(map[string]any)
	if envelope["command"] != "run-integrated" || data["runtime_mode"] != "offline_rehearsal" || data["operational_effect"] != "none" || data["new_risk"] != false || data["risk_access"] != false || data["broker_access"] != false || data["canary_eligible"] != false {
		t.Fatalf("authority envelope=%#v", envelope)
	}
	if data["reconciliation"].(map[string]any)["reason_code"] != "offline_reconciled" {
		t.Fatalf("reconciliation did not use replay fixture: %#v", data)
	}
	assertEnvelopeEvidence(t, envelope, false)
}

func integratedFixture(t *testing.T, cycleID, session string, noTrade bool, configurations []map[string]string) []byte {
	t.Helper()
	if configurations == nil {
		configurations = []map[string]string{}
	}
	max := 1
	allocations := make([]map[string]any, 0, len(configurations))
	for _, configuration := range configurations {
		allocations = append(allocations, map[string]any{"strategy_id": configuration["id"], "strategy_version": configuration["version"], "weight_bps": 10000})
	}
	if noTrade {
		max, allocations = 0, []map[string]any{}
	}
	target := 0
	value := map[string]any{
		"cycle_id": cycleID, "at": "2026-07-30T20:00:00+08:00", "product": "TMF",
		"policy_lease":            map[string]any{"schema_version": 1, "lease_id": "integrated-lease-" + cycleID, "lease_version": "1", "issued_at": "2026-07-30T00:00:00+08:00", "expires_at": "2026-07-31T00:00:00+08:00", "session": session, "strategy_allocations": allocations, "risk_budget": map[string]any{"max_contracts": max}, "no_trade": noTrade, "invalidation_conditions": []map[string]any{{"code": "offline", "description": "test"}}},
		"strategy_configurations": configurations,
		"replay": map[string]any{
			"portfolio_target":         target,
			"risk_decision":            map[string]any{"allowed": true, "reason_code": "offline_test"},
			"simulated_receipt":        map[string]any{"order_id": "order-" + cycleID, "target": target, "filled_contracts": target, "reason_code": "offline_fill"},
			"simulated_reconciliation": map[string]any{"actual_position": target, "reconciled": true, "reason_code": "offline_reconciled"},
		},
	}
	encoded, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	return encoded
}

func assertIntegratedUsageError(t *testing.T, manifest []byte) {
	t.Helper()
	stdout, _, code := runCLI(t, "run-integrated", "--input", writeFixture(t, manifest), "--output", filepath.Join(t.TempDir(), "rejected.json"))
	if code != 2 {
		t.Fatalf("integrated semantic rejection exit=%d stdout=%s", code, stdout)
	}
	envelope := decodeOnlyJSON(t, stdout)
	if envelope["command"] != "run-integrated" || envelope["status"] != "invalid" || envelope["error"].(map[string]any)["code"] != "invalid_manifest" {
		t.Fatalf("integrated semantic rejection envelope=%#v", envelope)
	}
}
