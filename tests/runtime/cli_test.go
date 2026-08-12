package runtime_test

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	goruntime "runtime"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

var (
	cliBinary string
	repoRoot  string
)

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

func TestCLIRunPaperUsesNormalRuntimeEntryAndPersistsFlatReview(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "paper.sqlite3")
	manifest := writeFixture(t, paperFixture("cli-local-paper", true))
	stdout, stderr, code := runCLI(t, "run-paper", "--input", manifest, "--db", dbPath)
	if code != 0 || len(stderr) != 0 {
		t.Fatalf("code=%d stderr=%q stdout=%s", code, stderr, stdout)
	}
	envelope := decodeOnlyJSON(t, stdout)
	data := envelope["data"].(map[string]any)
	if envelope["command"] != "run-paper" || envelope["status"] != "ok" || data["final_position"] != float64(0) || data["final_reconciled"] != true {
		t.Fatalf("envelope=%#v", envelope)
	}
	runtimeResult := data["runtime"].(map[string]any)
	if runtimeResult["runtime_mode"] != "local_paper" || runtimeResult["target"] != float64(1) || runtimeResult["new_risk"] != true || runtimeResult["broker_access"] != true || runtimeResult["canary_eligible"] != false {
		t.Fatalf("runtime=%#v", runtimeResult)
	}
	review := data["review"].(map[string]any)
	if review["execution_integrity"] != "passed" || review["edge_qualification"] != "UNKNOWN" {
		t.Fatalf("review=%#v", review)
	}
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	evidence, err := store.PaperCycleEvidence(context.Background(), "cli-local-paper")
	if err != nil || evidence.BrokerEventCount != 6 || evidence.FinalPosition != 0 || !evidence.FinalReconciled {
		t.Fatalf("evidence=%#v err=%v", evidence, err)
	}
	if err = store.Close(); err != nil {
		t.Fatal(err)
	}
	stdout, stderr, code = runCLI(t, "review-paper", "--cycle-id", "cli-local-paper", "--db", dbPath)
	if code != 0 || len(stderr) != 0 {
		t.Fatalf("review code=%d stderr=%q stdout=%s", code, stderr, stdout)
	}
	reviewEnvelope := decodeOnlyJSON(t, stdout)
	reviewData := reviewEnvelope["data"].(map[string]any)
	if reviewEnvelope["command"] != "review-paper" || reviewData["broker_event_count"] != float64(6) || reviewData["final_position"] != float64(0) || reviewData["review"].(map[string]any)["edge_qualification"] != "UNKNOWN" {
		t.Fatalf("review=%#v", reviewEnvelope)
	}
}

func TestCLIRunPaperRiskRejectionNeverCallsBroker(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "rejected.sqlite3")
	stdout, _, code := runCLI(t, "run-paper", "--input", writeFixture(t, paperFixture("cli-paper-rejected", false)), "--db", dbPath)
	if code != 5 {
		t.Fatalf("code=%d stdout=%s", code, stdout)
	}
	envelope := decodeOnlyJSON(t, stdout)
	data := envelope["data"].(map[string]any)
	runtimeResult := data["runtime"].(map[string]any)
	calls := data["calls"].(map[string]any)
	if runtimeResult["outcome"] != "risk_rejected" || runtimeResult["new_risk"] != false || calls["execution"] != float64(0) || data["final_position"] != float64(0) {
		t.Fatalf("data=%#v", data)
	}
}

func TestCLIRunPaperRecordsAgentFlatAsCompleteNoTradeCycle(t *testing.T) {
	value := fixtureObject(t, paperFixture("cli-paper-agent-flat", true))
	value["strategy_signals"].([]any)[0].(map[string]any)["direction"] = float64(0)
	encoded, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	stdout, stderr, code := runCLI(t, "run-paper", "--input", writeFixture(t, encoded), "--db", filepath.Join(t.TempDir(), "flat.sqlite3"))
	if code != 0 || len(stderr) != 0 {
		t.Fatalf("code=%d stderr=%q stdout=%s", code, stderr, stdout)
	}
	data := decodeOnlyJSON(t, stdout)["data"].(map[string]any)
	runtimeResult := data["runtime"].(map[string]any)
	calls := data["calls"].(map[string]any)
	if runtimeResult["outcome"] != "no_trade" || runtimeResult["target"] != float64(0) || calls["risk"] != float64(0) || calls["execution"] != float64(0) || calls["reconciliation"] != float64(1) {
		t.Fatalf("runtime=%#v calls=%#v", runtimeResult, calls)
	}
	if data["final_position"] != float64(0) || data["final_reconciled"] != true {
		t.Fatalf("data=%#v", data)
	}
}

func TestCLIRunPaperCashDecisionCompletesWithoutRiskOrBrokerAndPersistsDecision(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "cash.sqlite3")
	value := fixtureObject(t, paperFixture("cli-paper-cash-decision", true))
	lease := value["policy_lease"].(map[string]any)
	lease["no_trade"] = true
	lease["strategy_allocations"] = []any{}
	lease["risk_budget"].(map[string]any)["max_contracts"] = float64(0)
	value["strategy_signals"] = []any{}
	delete(value, "risk")
	delete(value, "broker")
	value["portfolio_decision"] = map[string]any{
		"decision":  "cash",
		"rationale": "沒有合格候選，保持現金並於下一個完整交易日重新評估。",
	}
	encoded, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	stdout, stderr, code := runCLI(t, "run-paper", "--input", writeFixture(t, encoded), "--db", dbPath)
	if code != 0 || len(stderr) != 0 {
		t.Fatalf("code=%d stderr=%q stdout=%s", code, stderr, stdout)
	}
	data := decodeOnlyJSON(t, stdout)["data"].(map[string]any)
	runtimeResult := data["runtime"].(map[string]any)
	calls := data["calls"].(map[string]any)
	if runtimeResult["outcome"] != "no_trade" || calls["risk"] != float64(0) || calls["execution"] != float64(0) || calls["reconciliation"] != float64(1) {
		t.Fatalf("runtime=%#v calls=%#v", runtimeResult, calls)
	}
	decision := runtimeResult["portfolio_decision"].(map[string]any)
	if decision["decision"] != "cash" || decision["rationale"] == "" {
		t.Fatalf("decision=%#v", decision)
	}
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	evidence, err := store.PaperCycleEvidence(context.Background(), "cli-paper-cash-decision")
	if err != nil || evidence.Runtime.PortfolioDecision == nil || evidence.Runtime.PortfolioDecision.Decision != "cash" || evidence.BrokerEventCount != 0 || !evidence.FinalReconciled {
		t.Fatalf("evidence=%#v err=%v", evidence, err)
	}
}

func TestCLIRunPaperPreservesSelectedStrategyIdentityThroughSQLiteReview(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "selected.sqlite3")
	value := fixtureObject(t, paperFixture("cli-paper-selected-identity", true))
	value["portfolio_decision"] = map[string]any{
		"decision":         "orders",
		"strategy_id":      "controlled",
		"strategy_version": "1",
		"rationale":        "今日唯一選中的策略具備完整可驗證 Signal。",
	}
	encoded, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	stdout, stderr, code := runCLI(t, "run-paper", "--input", writeFixture(t, encoded), "--db", dbPath)
	if code != 0 || len(stderr) != 0 {
		t.Fatalf("code=%d stderr=%q stdout=%s", code, stderr, stdout)
	}
	data := decodeOnlyJSON(t, stdout)["data"].(map[string]any)
	decision := data["runtime"].(map[string]any)["portfolio_decision"].(map[string]any)
	if decision["strategy_id"] != "controlled" || decision["strategy_version"] != "1" {
		t.Fatalf("runtime decision=%#v", decision)
	}
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	evidence, err := store.PaperCycleEvidence(context.Background(), "cli-paper-selected-identity")
	if err != nil || evidence.Runtime.PortfolioDecision == nil || evidence.Runtime.PortfolioDecision.StrategyID != "controlled" || evidence.Runtime.Signals[0].StrategyVersion != "1" {
		t.Fatalf("evidence=%#v err=%v", evidence, err)
	}
}

func TestCLIRunPaperRejectsMoreThanOneAllocationAtManifestSeam(t *testing.T) {
	value := fixtureObject(t, paperFixture("cli-paper-too-many-allocations", true))
	lease := value["policy_lease"].(map[string]any)
	lease["strategy_allocations"] = []any{
		map[string]any{"strategy_id": "controlled", "strategy_version": "1", "weight_bps": 5000},
		map[string]any{"strategy_id": "other", "strategy_version": "1", "weight_bps": 5000},
	}
	value["strategy_signals"] = []any{
		map[string]any{"strategy_id": "controlled", "strategy_version": "1", "direction": 1},
		map[string]any{"strategy_id": "other", "strategy_version": "1", "direction": 1},
	}
	encoded, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	stdout, _, code := runCLI(t, "run-paper", "--input", writeFixture(t, encoded), "--db", filepath.Join(t.TempDir(), "too-many.sqlite3"))
	if code != 2 || decodeOnlyJSON(t, stdout)["status"] != "invalid" {
		t.Fatalf("code=%d stdout=%s", code, stdout)
	}
}

func TestCLIRunPaperRejectsForeignPositioningEntryWithoutOpeningGuard(t *testing.T) {
	value := fixtureObject(t, paperFixture("cli-paper-foreign-guard-required", true))
	signal := value["strategy_signals"].([]any)[0].(map[string]any)
	signal["strategy_id"] = "tmf-foreign-options-agreement-only"
	signal["strategy_version"] = "0.1.0"
	allocation := value["policy_lease"].(map[string]any)["strategy_allocations"].([]any)[0].(map[string]any)
	allocation["strategy_id"] = "tmf-foreign-options-agreement-only"
	allocation["strategy_version"] = "0.1.0"
	encoded, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	stdout, _, code := runCLI(t, "run-paper", "--input", writeFixture(t, encoded), "--db", filepath.Join(t.TempDir(), "missing-guard.sqlite3"))
	if code != 2 {
		t.Fatalf("code=%d stdout=%s", code, stdout)
	}
	if got := decodeOnlyJSON(t, stdout); got["status"] != "invalid" {
		t.Fatalf("envelope=%#v", got)
	}
}

func TestCLIRunPaperOpeningGapGuardBlocksBeforeRiskAndBroker(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "opening-gap.sqlite3")
	value := fixtureObject(t, paperFixture("cli-paper-opening-gap", true))
	signal := value["strategy_signals"].([]any)[0].(map[string]any)
	signal["opening_gap_guard"] = map[string]any{
		"execution_date":                 "2026-08-11",
		"contract":                       "202609",
		"prior_close":                    45_000,
		"maximum_directional_gap_return": 0.01,
	}
	entry := value["broker"].(map[string]any)["entry_market"].(map[string]any)
	entry["contract"] = "202609"
	entry["observed_at"] = "2026-08-11T08:46:00+08:00"
	entry["open"] = 46_000
	entry["low"] = 45_950
	entry["high"] = 46_050
	entry["close"] = 46_000
	encoded, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}

	stdout, stderr, code := runCLI(t, "run-paper", "--input", writeFixture(t, encoded), "--db", dbPath)
	if code != 0 || len(stderr) != 0 {
		t.Fatalf("code=%d stderr=%q stdout=%s", code, stderr, stdout)
	}
	envelope := decodeOnlyJSON(t, stdout)
	data := envelope["data"].(map[string]any)
	runtimeResult := data["runtime"].(map[string]any)
	calls := data["calls"].(map[string]any)
	if runtimeResult["outcome"] != "no_trade" || runtimeResult["target"] != float64(0) {
		t.Fatalf("runtime=%#v", runtimeResult)
	}
	if calls["risk"] != float64(0) || calls["execution"] != float64(0) || calls["reconciliation"] != float64(1) {
		t.Fatalf("calls=%#v", calls)
	}
	if data["final_position"] != float64(0) || data["final_reconciled"] != true {
		t.Fatalf("data=%#v", data)
	}
}

func TestCLIRunPaperOpeningGapGuardAllowsBoundedDirection(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "opening-gap-allowed.sqlite3")
	value := fixtureObject(t, paperFixture("cli-paper-opening-gap-allowed", true))
	signal := value["strategy_signals"].([]any)[0].(map[string]any)
	signal["opening_gap_guard"] = map[string]any{
		"execution_date":                 "2026-08-11",
		"contract":                       "202609",
		"prior_close":                    45_000,
		"maximum_directional_gap_return": 0.01,
	}
	entry := value["broker"].(map[string]any)["entry_market"].(map[string]any)
	entry["contract"] = "202609"
	entry["observed_at"] = "2026-08-11T08:46:00+08:00"
	entry["open"] = 45_400
	entry["low"] = 44_900
	entry["high"] = 45_500
	entry["close"] = 45_000
	encoded, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}

	stdout, stderr, code := runCLI(t, "run-paper", "--input", writeFixture(t, encoded), "--db", dbPath)
	if code != 0 || len(stderr) != 0 {
		t.Fatalf("code=%d stderr=%q stdout=%s", code, stderr, stdout)
	}
	envelope := decodeOnlyJSON(t, stdout)
	data := envelope["data"].(map[string]any)
	runtimeResult := data["runtime"].(map[string]any)
	calls := data["calls"].(map[string]any)
	if runtimeResult["outcome"] != "reconciled" || runtimeResult["target"] != float64(1) {
		t.Fatalf("runtime=%#v", runtimeResult)
	}
	if calls["risk"] != float64(1) || calls["execution"] != float64(1) || calls["reconciliation"] != float64(1) {
		t.Fatalf("calls=%#v", calls)
	}
	guardResult := runtimeResult["signals"].([]any)[0].(map[string]any)["entry_guard_result"].(map[string]any)
	if guardResult["passed"] != true || guardResult["reason_code"] != "opening_gap_allowed" {
		t.Fatalf("guard result=%#v", guardResult)
	}
}

func TestCLIRunPaperOpeningGapGuardFailsClosedOnInvalidOpeningEvidence(t *testing.T) {
	tests := []struct {
		name   string
		reason string
		mutate func(map[string]any)
	}{
		{
			name:   "contract mismatch",
			reason: "opening_contract_mismatch",
			mutate: func(entry map[string]any) { entry["contract"] = "202610" },
		},
		{
			name:   "stale observation",
			reason: "opening_observation_stale",
			mutate: func(entry map[string]any) { entry["observed_at"] = "2026-08-10T08:46:00+08:00" },
		},
		{
			name:   "incomplete first minute",
			reason: "opening_observation_missing",
			mutate: func(entry map[string]any) { entry["completed"] = false },
		},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			cycleID := "cli-paper-guard-" + strings.ReplaceAll(test.name, " ", "-")
			value := fixtureObject(t, paperFixture(cycleID, true))
			signal := value["strategy_signals"].([]any)[0].(map[string]any)
			signal["opening_gap_guard"] = map[string]any{
				"execution_date":                 "2026-08-11",
				"contract":                       "202609",
				"prior_close":                    45_000,
				"maximum_directional_gap_return": 0.01,
			}
			entry := value["broker"].(map[string]any)["entry_market"].(map[string]any)
			entry["contract"] = "202609"
			entry["observed_at"] = "2026-08-11T08:46:00+08:00"
			test.mutate(entry)
			encoded, err := json.Marshal(value)
			if err != nil {
				t.Fatal(err)
			}

			stdout, stderr, code := runCLI(t, "run-paper", "--input", writeFixture(t, encoded), "--db", filepath.Join(t.TempDir(), "guard.sqlite3"))
			if code != 0 || len(stderr) != 0 {
				t.Fatalf("code=%d stderr=%q stdout=%s", code, stderr, stdout)
			}
			data := decodeOnlyJSON(t, stdout)["data"].(map[string]any)
			runtimeResult := data["runtime"].(map[string]any)
			guardResult := runtimeResult["signals"].([]any)[0].(map[string]any)["entry_guard_result"].(map[string]any)
			calls := data["calls"].(map[string]any)
			if runtimeResult["outcome"] != "no_trade" || guardResult["reason_code"] != test.reason || calls["risk"] != float64(0) || calls["execution"] != float64(0) {
				t.Fatalf("runtime=%#v calls=%#v", runtimeResult, calls)
			}
		})
	}
}

func paperFixture(cycleID string, approved bool) []byte {
	protectiveStop := 44_608
	if !approved {
		protectiveStop = 45_010
	}
	value := map[string]any{
		"cycle_id": cycleID, "at": "2026-08-11T09:00:00+08:00",
		"policy_lease":     map[string]any{"schema_version": 1, "lease_id": "lease-" + cycleID, "lease_version": "1", "issued_at": "2026-08-11T08:00:00+08:00", "expires_at": "2026-08-11T14:00:00+08:00", "session": "day", "strategy_allocations": []map[string]any{{"strategy_id": "controlled", "strategy_version": "1", "weight_bps": 10000}}, "risk_budget": map[string]any{"max_contracts": 1}, "no_trade": false, "invalidation_conditions": []map[string]any{{"code": "controlled", "description": "integration test"}}},
		"market":           map[string]any{"frame_id": "controlled-day", "session": "day"},
		"strategy_signals": []map[string]any{{"strategy_id": "controlled", "strategy_version": "1", "direction": 1}},
		"risk":             map[string]any{"evidence": map[string]any{"kind": "risk_decision", "path": "memory://controlled-risk", "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}},
		"broker": map[string]any{
			"protective_stop_twd": protectiveStop,
			"entry_market":        map[string]any{"evidence_id": "controlled-entry", "session": "day", "observed_at": "2026-08-11T09:00:00+08:00", "open": 45_000, "low": 44_900, "high": 45_100, "close": 45_000, "completed": true},
			"exit_market":         map[string]any{"evidence_id": "controlled-exit", "session": "day", "observed_at": "2026-08-11T13:45:00+08:00", "open": 45_020, "low": 44_900, "high": 45_100, "close": 45_020, "completed": true},
		},
	}
	encoded, _ := json.Marshal(value)
	return encoded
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
