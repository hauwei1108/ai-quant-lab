package orchestration_test

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"regexp"
	"strings"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/orchestration"
)

const contractBatch = "parent-child-orchestration-governance-20260808-contract-closure-1"

type fakeResolver struct {
	existing map[string]string
	errors   map[string]error
}

func (r fakeResolver) ResolveExisting(path string) (string, bool, error) {
	canonical := normalizeForFake(path)
	if err := r.errors[canonical]; err != nil {
		return "", false, err
	}
	resolved, ok := r.existing[canonical]
	return resolved, ok, nil
}

func normalizeForFake(path string) string {
	path = strings.ReplaceAll(path, `\`, "/")
	return strings.ToLower(strings.TrimRight(path, "/"))
}

func resolver() fakeResolver {
	return fakeResolver{existing: map[string]string{`c:/repo`: `c:/repo`}}
}

func expected(status string) orchestration.ExpectedParentReportBinding {
	return orchestration.ExpectedParentReportBinding{
		TaskID:        "close-orchestration-gate-contract",
		ChildThreadID: "019fe0dd-8fde-7693-8bee-645cee0fbb59",
		FanoutBatchID: contractBatch,
		HandoffStatus: status,
		HandoffPath:   "workspace/handoffs/example.md",
		HandoffSHA256: strings.Repeat("b", 64),
	}
}

func validReport(status string) orchestration.ParentReport {
	report := orchestration.ParentReport{
		TaskID:             "close-orchestration-gate-contract",
		Status:             "ready_for_parent_fan_in",
		TerminalStatus:     status,
		ChildThreadID:      "019fe0dd-8fde-7693-8bee-645cee0fbb59",
		FanoutBatchID:      contractBatch,
		ChangedPaths:       []string{"internal/orchestration/path.go", "workspace/handoffs/example.md"},
		ChangedFilesSHA256: []orchestration.ChangedFileSHA256{{Path: "internal/orchestration/path.go", SHA256: strings.Repeat("a", 64)}},
		Tests:              []orchestration.ParentReportTest{{Command: "go test", Status: "passed", Evidence: "ok"}},
		Blockers:           []string{},
		HandoffPath:        "workspace/handoffs/example.md",
		HandoffSHA256:      strings.Repeat("b", 64),
		CommitSHA:          strings.Repeat("c", 40),
		RemoteSHA:          strings.Repeat("c", 40),
		NextStep:           "父Thread驗證fan-in",
	}
	return report
}

func decode(t *testing.T, report orchestration.ParentReport, binding orchestration.ExpectedParentReportBinding) orchestration.ParentReport {
	t.Helper()
	data, err := json.Marshal(report)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := orchestration.DecodeAndValidateParentReport(data, binding, `C:\repo`, resolver())
	if err != nil {
		t.Fatalf("strict seam拒絕有效Report：%v", err)
	}
	return decoded
}

func TestStrictReportBindingAndCanonicalReturn(t *testing.T) {
	decoded := decode(t, validReport("complete"), expected("complete"))
	if !reflect.DeepEqual(decoded.ChangedPaths, []string{"internal/orchestration/path.go", "workspace/handoffs/example.md"}) {
		t.Fatalf("Report未回傳canonical paths：%v", decoded.ChangedPaths)
	}
	if decoded.ChangedFilesSHA256[0].Path != "internal/orchestration/path.go" || decoded.HandoffPath != "workspace/handoffs/example.md" {
		t.Fatal("Report path必須是lowercase slash的repo-relative canonical值")
	}
}

func TestStrictReportRejectsEveryExpectedIdentityMismatch(t *testing.T) {
	tests := []struct {
		name   string
		mutate func(*orchestration.ExpectedParentReportBinding)
	}{
		{"wrong_task", func(e *orchestration.ExpectedParentReportBinding) { e.TaskID = "other" }},
		{"wrong_child", func(e *orchestration.ExpectedParentReportBinding) {
			e.ChildThreadID = "019fe0dd-8fde-7693-8bee-645cee0fbb58"
		}},
		{"wrong_batch", func(e *orchestration.ExpectedParentReportBinding) { e.FanoutBatchID = "wrong-batch" }},
		{"wrong_handoff_status", func(e *orchestration.ExpectedParentReportBinding) { e.HandoffStatus = "blocked" }},
		{"wrong_handoff_path", func(e *orchestration.ExpectedParentReportBinding) { e.HandoffPath = "workspace/handoffs/other.md" }},
		{"wrong_handoff_sha", func(e *orchestration.ExpectedParentReportBinding) { e.HandoffSHA256 = strings.Repeat("d", 64) }},
	}
	data, _ := json.Marshal(validReport("complete"))
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			binding := expected("complete")
			test.mutate(&binding)
			if _, err := orchestration.DecodeAndValidateParentReport(data, binding, `C:\repo`, resolver()); err == nil {
				t.Fatal("identity mismatch必須fail closed")
			}
		})
	}
}

func TestStrictDecoderRejectsUnknownTrailingAndEveryNestedFieldBreak(t *testing.T) {
	valid, _ := json.Marshal(validReport("complete"))
	if _, err := orchestration.DecodeAndValidateParentReport(append(valid, []byte(" {}")...), expected("complete"), `C:\repo`, resolver()); err == nil {
		t.Fatal("trailing JSON value必須拒絕")
	}
	if _, err := orchestration.DecodeAndValidateParentReport([]byte(`{"unknown":true}`), expected("complete"), `C:\repo`, resolver()); err == nil {
		t.Fatal("unknown root field必須拒絕")
	}
	for _, mutate := range []func(map[string]any){
		func(v map[string]any) {
			v["changed_files_sha256"] = []any{map[string]any{"path": "", "sha256": strings.Repeat("a", 64)}}
		},
		func(v map[string]any) {
			v["changed_files_sha256"] = []any{map[string]any{"path": "internal/orchestration/path.go", "sha256": "bad"}}
		},
		func(v map[string]any) {
			v["tests"] = []any{map[string]any{"command": "", "status": "passed", "evidence": "ok"}}
		},
		func(v map[string]any) {
			v["tests"] = []any{map[string]any{"command": "go test", "status": "unknown", "evidence": "ok"}}
		},
		func(v map[string]any) {
			v["tests"] = []any{map[string]any{"command": "go test", "status": "passed", "evidence": ""}}
		},
		func(v map[string]any) {
			v["tests"] = []any{map[string]any{"command": "go test", "status": "passed", "evidence": "ok", "unknown": true}}
		},
	} {
		var payload map[string]any
		_ = json.Unmarshal(valid, &payload)
		mutate(payload)
		broken, _ := json.Marshal(payload)
		if _, err := orchestration.DecodeAndValidateParentReport(broken, expected("complete"), `C:\repo`, resolver()); err == nil {
			t.Fatal("破壞nested payload必須拒絕")
		}
	}
}

func TestFanInRejectsWrongBatchDuplicatesAndWrongEvidenceCount(t *testing.T) {
	report, _ := json.Marshal(validReport("complete"))
	child := orchestration.ExpectedChildEvidence{ParentReport: expected("complete")}
	valid := orchestration.FanInVerification{RepositoryRoot: `C:\repo`, ExpectedFanoutBatchID: contractBatch, ExpectedChildren: []orchestration.ExpectedChildEvidence{child}, ParentReports: [][]byte{report}}
	if !orchestration.EvaluateFanInVerification(valid, resolver()).Allowed {
		t.Fatal("完整的預期child evidence必須可fan-in")
	}
	wrongBatch := valid
	wrongBatch.ExpectedChildren[0].ParentReport.FanoutBatchID = "wrong-batch"
	if orchestration.EvaluateFanInVerification(wrongBatch, resolver()).Allowed {
		t.Fatal("錯batch必須拒絕")
	}
	duplicate := valid
	duplicate.ExpectedChildren = append(duplicate.ExpectedChildren, child)
	duplicate.ParentReports = append(duplicate.ParentReports, report)
	if orchestration.EvaluateFanInVerification(duplicate, resolver()).Allowed {
		t.Fatal("重複task/child/handoff必須拒絕")
	}
	missing := valid
	missing.ParentReports = nil
	if orchestration.EvaluateFanInVerification(missing, resolver()).Allowed {
		t.Fatal("漏Report必須拒絕")
	}
	extra := valid
	extra.ParentReports = append(extra.ParentReports, report)
	if orchestration.EvaluateFanInVerification(extra, resolver()).Allowed {
		t.Fatal("多Report必須拒絕")
	}
}

func TestFanInRejectsDuplicateTaskOnly(t *testing.T) {
	report, _ := json.Marshal(validReport("complete"))
	first := orchestration.ExpectedChildEvidence{ParentReport: expected("complete")}
	second := orchestration.ExpectedChildEvidence{ParentReport: expected("complete")}
	second.ParentReport.ChildThreadID = "019fe0dd-8fde-7693-8bee-645cee0fbb58"
	second.ParentReport.HandoffPath = "workspace/handoffs/second.md"
	input := orchestration.FanInVerification{RepositoryRoot: `C:\repo`, ExpectedFanoutBatchID: contractBatch, ExpectedChildren: []orchestration.ExpectedChildEvidence{first, second}, ParentReports: [][]byte{report, report}}
	if orchestration.EvaluateFanInVerification(input, resolver()).Allowed {
		t.Fatal("duplicate task only must be rejected")
	}
}

func TestFanInRejectsDuplicateChildOnly(t *testing.T) {
	report, _ := json.Marshal(validReport("complete"))
	first := orchestration.ExpectedChildEvidence{ParentReport: expected("complete")}
	second := orchestration.ExpectedChildEvidence{ParentReport: expected("complete")}
	second.ParentReport.TaskID = "second-task"
	second.ParentReport.HandoffPath = "workspace/handoffs/second.md"
	input := orchestration.FanInVerification{RepositoryRoot: `C:\repo`, ExpectedFanoutBatchID: contractBatch, ExpectedChildren: []orchestration.ExpectedChildEvidence{first, second}, ParentReports: [][]byte{report, report}}
	if orchestration.EvaluateFanInVerification(input, resolver()).Allowed {
		t.Fatal("duplicate child only must be rejected")
	}
}

func TestFanInRejectsDuplicateHandoffOnly(t *testing.T) {
	report, _ := json.Marshal(validReport("complete"))
	first := orchestration.ExpectedChildEvidence{ParentReport: expected("complete")}
	second := orchestration.ExpectedChildEvidence{ParentReport: expected("complete")}
	second.ParentReport.TaskID = "second-task"
	second.ParentReport.ChildThreadID = "019fe0dd-8fde-7693-8bee-645cee0fbb58"
	input := orchestration.FanInVerification{RepositoryRoot: `C:\repo`, ExpectedFanoutBatchID: contractBatch, ExpectedChildren: []orchestration.ExpectedChildEvidence{first, second}, ParentReports: [][]byte{report, report}}
	if orchestration.EvaluateFanInVerification(input, resolver()).Allowed {
		t.Fatal("duplicate handoff only must be rejected")
	}
}

func TestStrictReportRejectsRawNoncanonicalAndADSPaths(t *testing.T) {
	tests := []struct {
		name   string
		mutate func(*orchestration.ParentReport)
	}{
		{"changed_path_case", func(r *orchestration.ParentReport) { r.ChangedPaths[0] = "Internal/orchestration/path.go" }},
		{"digest_path_separator", func(r *orchestration.ParentReport) { r.ChangedFilesSHA256[0].Path = `internal\orchestration\path.go` }},
		{"handoff_dot", func(r *orchestration.ParentReport) { r.HandoffPath = "workspace/handoffs/./example.md" }},
		{"alternate_data_stream", func(r *orchestration.ParentReport) { r.ChangedPaths[0] = "internal/orchestration/path.go:stream" }},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			report := validReport("complete")
			test.mutate(&report)
			data, _ := json.Marshal(report)
			if _, err := orchestration.DecodeAndValidateParentReport(data, expected("complete"), `C:\repo`, resolver()); err == nil {
				t.Fatal("raw noncanonical或ADS path必須拒絕")
			}
		})
	}
}

func TestBlockedNoChangeReportIsAllowedOnlyWithTraceableEvidence(t *testing.T) {
	report := validReport("blocked")
	report.ChangedPaths = []string{"workspace/handoffs/example.md"}
	report.ChangedFilesSHA256 = []orchestration.ChangedFileSHA256{}
	report.Tests = []orchestration.ParentReportTest{}
	report.Blockers = []string{"frozen binding不一致"}
	decode(t, report, expected("blocked"))
	report.Blockers = []string{}
	data, _ := json.Marshal(report)
	if _, err := orchestration.DecodeAndValidateParentReport(data, expected("blocked"), `C:\repo`, resolver()); err == nil {
		t.Fatal("non-complete無blocker或failed/not_run evidence必須拒絕")
	}
}

func TestCompleteRequiresChangedDigestAndPassedTest(t *testing.T) {
	tests := []struct {
		name   string
		mutate func(*orchestration.ParentReport)
	}{
		{"empty_tests", func(r *orchestration.ParentReport) { r.Tests = []orchestration.ParentReportTest{} }},
		{"failed_test", func(r *orchestration.ParentReport) { r.Tests[0].Status = "failed" }},
		{"blocker", func(r *orchestration.ParentReport) { r.Blockers = []string{"x"} }},
		{"empty_digest", func(r *orchestration.ParentReport) { r.ChangedFilesSHA256 = []orchestration.ChangedFileSHA256{} }},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			report := validReport("complete")
			test.mutate(&report)
			data, _ := json.Marshal(report)
			if _, err := orchestration.DecodeAndValidateParentReport(data, expected("complete"), `C:\repo`, resolver()); err == nil {
				t.Fatal("無效complete Report必須拒絕")
			}
		})
	}
}

func TestWindowsRootRemovalIsCaseInsensitiveAndComponentBounded(t *testing.T) {
	resolver := fakeResolver{existing: map[string]string{
		`c:/repo`:               `C:/Repo`,
		`c:/repo/internal`:      `C:/REPO/Internal`,
		`c:/repo/internal/x.go`: `C:/REPO/Internal/X.go`,
	}}
	path, err := orchestration.CanonicalRepositoryPath(`C:\repo`, `internal\x.go`, resolver)
	if err != nil || path != "internal/x.go" {
		t.Fatalf("case-insensitive root removal錯誤 path=%q err=%v", path, err)
	}
	if _, err := orchestration.CanonicalRepositoryPath(`C:\repo`, `internal\x.go:stream`, resolver); err == nil {
		t.Fatal("ADS colon必須拒絕")
	}
}

func TestOSResolverUsesRealFilesystemSeam(t *testing.T) {
	root := t.TempDir()
	if err := os.WriteFile(filepath.Join(root, "x.txt"), []byte("x"), 0o600); err != nil {
		t.Fatal(err)
	}
	if got, err := orchestration.CanonicalRepositoryPath(root, "x.txt", orchestration.OSResolver{}); err != nil || got != "x.txt" {
		t.Fatalf("OSResolver path=%q err=%v", got, err)
	}
}

func TestFanOutStillRejectsConflictingAndUnknownWrites(t *testing.T) {
	in := orchestration.FanOutPreflight{RepositoryRoot: `C:\repo`, DependenciesSatisfied: true, WriteSets: [][]string{{"a/b"}, {"a/b/c"}}, ParentReportTransport: "native_subagent_return", MaxParallelChildren: 2}
	if orchestration.EvaluateFanOutPreflight(in, resolver()).Allowed {
		t.Fatal("component ancestor conflict必須拒絕")
	}
	in.WriteSets = [][]string{{"a/b"}, {"a/beta"}}
	if !orchestration.EvaluateFanOutPreflight(in, resolver()).Allowed {
		t.Fatal("a/b與a/beta不應衝突")
	}
	in.RepositoryRoot = ""
	if orchestration.EvaluateFanOutPreflight(in, resolver()).Allowed {
		t.Fatal("unknown root必須拒絕")
	}
}

func TestSchemaIsExhaustiveAndStrictSeamRejectsBrokenPayloads(t *testing.T) {
	content, err := os.ReadFile(`../../workspace/templates/platform-parent-report.yaml`)
	if err != nil {
		t.Fatal(err)
	}
	var schema map[string]any
	if err := json.Unmarshal(content, &schema); err != nil {
		t.Fatal(err)
	}
	assertSchemaObject(t, schema, []string{"task_id", "status", "terminal_status", "child_thread_id", "fanout_batch_id", "changed_paths", "changed_files_sha256", "tests", "blockers", "handoff_path", "handoff_sha256", "commit_sha", "remote_sha", "next_step"})
	properties := schema["properties"].(map[string]any)
	for field, format := range map[string]string{
		"child_thread_id": "thread_id", "handoff_path": "canonical_repository_relative_path", "handoff_sha256": "lowercase_hex_64", "commit_sha": "lowercase_hex_40", "remote_sha": "lowercase_hex_40",
	} {
		assertStringProperty(t, properties[field].(map[string]any), format)
	}
	for _, field := range []string{"task_id", "status", "terminal_status", "fanout_batch_id", "next_step"} {
		if properties[field].(map[string]any)["type"] != "string" {
			t.Fatalf("root property %s型別錯誤", field)
		}
	}
	for _, field := range []string{"status", "terminal_status"} {
		if _, ok := properties[field].(map[string]any)["enum"].([]any); !ok {
			t.Fatalf("root property %s缺少enum", field)
		}
	}
	assertSchemaArray(t, properties["changed_paths"].(map[string]any), true, true)
	assertStringProperty(t, properties["changed_paths"].(map[string]any)["items"].(map[string]any), "canonical_repository_relative_path")
	assertSchemaArray(t, properties["changed_files_sha256"].(map[string]any), false, false)
	digest := properties["changed_files_sha256"].(map[string]any)["items"].(map[string]any)
	assertSchemaObject(t, digest, []string{"path", "sha256"})
	if digest["properties"].(map[string]any)["path"].(map[string]any)["minLength"] != float64(1) {
		t.Fatal("digest path必須有minLength")
	}
	assertStringProperty(t, digest["properties"].(map[string]any)["path"].(map[string]any), "canonical_repository_relative_path")
	assertStringProperty(t, digest["properties"].(map[string]any)["sha256"].(map[string]any), "lowercase_hex_64")
	tests := properties["tests"].(map[string]any)["items"].(map[string]any)
	assertSchemaObject(t, tests, []string{"command", "status", "evidence"})
	for _, field := range []string{"command", "status", "evidence"} {
		if tests["properties"].(map[string]any)[field].(map[string]any)["type"] != "string" {
			t.Fatalf("test nested property %s型別錯誤", field)
		}
	}
	if _, ok := tests["properties"].(map[string]any)["status"].(map[string]any)["enum"].([]any); !ok {
		t.Fatal("test status缺少enum")
	}
	blockers := properties["blockers"].(map[string]any)
	if blockers["type"] != "array" || blockers["items"].(map[string]any)["type"] != "string" || blockers["items"].(map[string]any)["minLength"] != float64(1) {
		t.Fatal("blockers nested schema錯誤")
	}
	if len(schema["x-invariants"].([]any)) < 5 || len(schema["allOf"].([]any)) != 2 {
		t.Fatal("schema缺少complete/non-complete與digest invariants")
	}
	conditions := schema["allOf"].([]any)
	completeThen := conditions[0].(map[string]any)["then"].(map[string]any)["properties"].(map[string]any)
	if completeThen["changed_files_sha256"].(map[string]any)["minItems"] != float64(1) || completeThen["tests"].(map[string]any)["minItems"] != float64(1) || completeThen["blockers"].(map[string]any)["maxItems"] != float64(0) {
		t.Fatal("complete minItems條件錯誤")
	}
	if _, ok := conditions[1].(map[string]any)["then"].(map[string]any)["anyOf"].([]any); !ok {
		t.Fatal("non-complete必須有blocker或failed/not_run條件")
	}
	valid := validReport("complete")
	decode(t, valid, expected("complete"))
	for _, field := range []string{"task_id", "status", "terminal_status", "child_thread_id", "fanout_batch_id", "changed_paths", "changed_files_sha256", "tests", "blockers", "handoff_path", "handoff_sha256", "commit_sha", "remote_sha", "next_step"} {
		payload, _ := json.Marshal(valid)
		var object map[string]any
		_ = json.Unmarshal(payload, &object)
		delete(object, field)
		broken, _ := json.Marshal(object)
		if _, err := orchestration.DecodeAndValidateParentReport(broken, expected("complete"), `C:\repo`, resolver()); err == nil {
			t.Fatalf("缺少root欄位%s必須拒絕", field)
		}
	}
}

func assertStringProperty(t *testing.T, value map[string]any, format string) {
	t.Helper()
	if value["type"] != "string" || value["format"] != format || value["minLength"] == nil {
		t.Fatalf("string schema format=%s不完整：%v", format, value)
	}
}

func assertSchemaObject(t *testing.T, value map[string]any, required []string) {
	t.Helper()
	if value["type"] != "object" || value["additionalProperties"] != false {
		t.Fatal("schema object契約錯誤")
	}
	actual := value["required"].([]any)
	if len(actual) != len(required) {
		t.Fatalf("schema required數量錯誤：%v", actual)
	}
	properties := value["properties"].(map[string]any)
	for _, field := range required {
		if _, ok := properties[field]; !ok {
			t.Fatalf("schema properties缺少%s", field)
		}
	}
}

func assertSchemaArray(t *testing.T, value map[string]any, minItems, unique bool) {
	t.Helper()
	if value["type"] != "array" {
		t.Fatal("schema array型別錯誤")
	}
	if minItems && value["minItems"] != float64(1) {
		t.Fatal("schema array缺少minItems")
	}
	if unique && value["uniqueItems"] != true {
		t.Fatal("changed_paths必須uniqueItems")
	}
}

func TestTemplatesKeepExactFieldsAndOneCanonicalReceipt(t *testing.T) {
	expectedFields := []string{"task_id", "status", "terminal_status", "child_thread_id", "fanout_batch_id", "changed_paths", "changed_files_sha256", "tests", "blockers", "handoff_path", "handoff_sha256", "commit_sha", "remote_sha", "next_step"}
	requiredLine := regexp.MustCompile(`(?m)^\s*required_fields:\s*\[([^\]]+)\]`)
	for _, path := range []string{"../../workspace/templates/platform-plan.yaml", "../../workspace/templates/platform-execution-handoff.md"} {
		content, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		for _, match := range requiredLine.FindAllStringSubmatch(string(content), -1) {
			if got := strings.Split(strings.ReplaceAll(match[1], " ", ""), ","); !reflect.DeepEqual(got, expectedFields) {
				t.Fatalf("%s required fields不一致：%v", path, got)
			}
		}
	}
	plan, err := os.ReadFile("../../workspace/plans/parent-child-orchestration-governance-1.0.4.yaml")
	if err != nil {
		t.Fatal(err)
	}
	if strings.Count(string(plan), "fan_in_receipt:") != 1 || !strings.Contains(string(plan), "artifact_path: workspace/decision-impact-scans/parent-child-orchestration-20260808-final-rescan.yaml") {
		t.Fatal("Frozen Plan只可保留一個canonical fan-in receipt path")
	}
}

func TestGovernanceContractsRequireBatchLevelStrictValidation(t *testing.T) {
	for _, path := range []string{
		"../../skills/platform-plan-execution/SKILL.md",
		"../../workflows/platform/plan-to-execution-model-separation.md",
		"../../agents/platform-planner/AGENT.md",
		"../../agents/platform-implementation/AGENT.md",
		"../../workspace/templates/platform-plan.yaml",
		"../../workspace/templates/platform-execution-handoff.md",
	} {
		content, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		if !strings.Contains(string(content), "ExpectedFanoutBatchID") {
			t.Fatalf("%s must require ExpectedFanoutBatchID", path)
		}
	}
}

func TestArchivedPlanHandoffAndIndependentReportFixtureShareBatch(t *testing.T) {
	plan, err := os.ReadFile(`../../workspace/plans/parent-child-orchestration-governance-1.0.4.yaml`)
	if err != nil {
		t.Fatal(err)
	}
	handoff, err := os.ReadFile(`../../workspace/handoffs/parent-child-orchestration-governance-1.0.4.md`)
	if err != nil {
		t.Fatal(err)
	}
	planBatch := yamlScalar(t, plan, "fanout_batch_id")
	handoffBatch := yamlScalar(t, handoff, "fanout_batch_id")
	const independentReportFixture = `{"task_id":"close-orchestration-gate-contract","status":"ready_for_parent_fan_in","terminal_status":"complete","child_thread_id":"019fe0dd-8fde-7693-8bee-645cee0fbb59","fanout_batch_id":"parent-child-orchestration-governance-20260808-contract-closure-1","changed_paths":["internal/orchestration/path.go","workspace/handoffs/parent-child-orchestration-governance-1.0.4.md"],"changed_files_sha256":[{"path":"internal/orchestration/path.go","sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}],"tests":[{"command":"go test","status":"passed","evidence":"ok"}],"blockers":[],"handoff_path":"workspace/handoffs/parent-child-orchestration-governance-1.0.4.md","handoff_sha256":"923ac66d7aefc74a5e0df693038240486232d6c6e8d822413e1f73bc12357e7e","commit_sha":"cccccccccccccccccccccccccccccccccccccccc","remote_sha":"cccccccccccccccccccccccccccccccccccccccc","next_step":"parent fan-in"}`
	var report orchestration.ParentReport
	if err := json.Unmarshal([]byte(independentReportFixture), &report); err != nil {
		t.Fatal(err)
	}
	if planBatch != handoffBatch || handoffBatch != report.FanoutBatchID {
		t.Fatalf("independent Plan/Handoff/Report batches differ: %q %q %q", planBatch, handoffBatch, report.FanoutBatchID)
	}
	actualHandoffHash := sha256.Sum256(handoff)
	if got := hex.EncodeToString(actualHandoffHash[:]); got != report.HandoffSHA256 {
		t.Fatalf("immutable Handoff hash mismatch: %s", got)
	}
	binding := orchestration.ExpectedParentReportBinding{TaskID: rootYAMLScalar(t, handoff, "task_id"), ChildThreadID: rootYAMLScalar(t, handoff, "child_thread_id"), FanoutBatchID: handoffBatch, HandoffStatus: rootYAMLScalar(t, handoff, "status"), HandoffPath: report.HandoffPath, HandoffSHA256: report.HandoffSHA256}
	if _, err := orchestration.DecodeAndValidateParentReport([]byte(independentReportFixture), binding, `C:\repo`, resolver()); err != nil {
		t.Fatalf("independent archive fixture must pass strict seam: %v", err)
	}
}

func yamlScalar(t *testing.T, content []byte, key string) string {
	t.Helper()
	re := regexp.MustCompile(`(?m)^\s*` + regexp.QuoteMeta(key) + `:\s*([^\s#]+)\s*$`)
	match := re.FindSubmatch(content)
	if len(match) != 2 {
		t.Fatalf("missing YAML scalar %q", key)
	}
	return string(match[1])
}

func rootYAMLScalar(t *testing.T, content []byte, key string) string {
	t.Helper()
	re := regexp.MustCompile(`(?m)^` + regexp.QuoteMeta(key) + `:\s*([^\s#]+)\s*$`)
	match := re.FindSubmatch(content)
	if len(match) != 2 {
		t.Fatalf("missing root YAML scalar %q", key)
	}
	return string(match[1])
}

func TestSchemaAndStrictSeamAgreeOnPayloadMatrix(t *testing.T) {
	schema, err := os.ReadFile(`../../workspace/templates/platform-parent-report.yaml`)
	if err != nil {
		t.Fatal(err)
	}
	blockedNoChange := validReport("blocked")
	blockedNoChange.ChangedPaths = []string{"workspace/handoffs/example.md"}
	blockedNoChange.ChangedFilesSHA256 = []orchestration.ChangedFileSHA256{}
	blockedNoChange.Tests = []orchestration.ParentReportTest{}
	blockedNoChange.Blockers = []string{"frozen binding mismatch"}
	blockedWithoutEvidence := blockedNoChange
	blockedWithoutEvidence.Blockers = []string{}
	blockedWithFailedTest := blockedNoChange
	blockedWithFailedTest.Blockers = []string{}
	blockedWithFailedTest.Tests = []orchestration.ParentReportTest{{Command: "go test", Status: "failed", Evidence: "failed as expected"}}
	blockedNullChangedPaths := blockedNoChange
	blockedNullChangedPaths.ChangedPaths = nil
	blockedNullDigests := blockedNoChange
	blockedNullDigests.ChangedFilesSHA256 = nil
	blockedNullTests := blockedNoChange
	blockedNullTests.Tests = nil
	blockedNullBlockers := blockedWithFailedTest
	blockedNullBlockers.Blockers = nil

	cases := []struct {
		name   string
		report orchestration.ParentReport
		want   bool
	}{
		{"complete_valid", validReport("complete"), true},
		{"complete_failed_test", func() orchestration.ParentReport {
			r := validReport("complete")
			r.Tests[0].Status = "failed"
			return r
		}(), false},
		{"blocked_no_change", blockedNoChange, true},
		{"blocked_without_evidence", blockedWithoutEvidence, false},
		{"blocked_failed_test_evidence", blockedWithFailedTest, true},
		{"null_changed_paths", blockedNullChangedPaths, false},
		{"null_changed_files_sha256", blockedNullDigests, false},
		{"null_tests", blockedNullTests, false},
		{"null_blockers", blockedNullBlockers, false},
	}
	for _, test := range cases {
		t.Run(test.name, func(t *testing.T) {
			payload, err := json.Marshal(test.report)
			if err != nil {
				t.Fatal(err)
			}
			schemaValid := validatesWithDraft202012(t, schema, payload)
			_, goErr := orchestration.DecodeAndValidateParentReport(payload, expected(test.report.TerminalStatus), `C:\repo`, resolver())
			goValid := goErr == nil
			if schemaValid != goValid {
				t.Fatalf("schema=%t Go=%t must agree: %v", schemaValid, goValid, goErr)
			}
			if goValid != test.want {
				t.Fatalf("valid=%t want=%t err=%v", goValid, test.want, goErr)
			}
		})
	}
}

func validatesWithDraft202012(t *testing.T, schema, payload []byte) bool {
	t.Helper()
	envelope, err := json.Marshal(map[string]json.RawMessage{"schema": schema, "payload": payload})
	if err != nil {
		t.Fatal(err)
	}
	command := exec.Command("python", "-c", `import json,sys; from jsonschema import Draft202012Validator; value=json.load(sys.stdin); sys.exit(0 if not list(Draft202012Validator(value["schema"]).iter_errors(value["payload"])) else 1)`)
	command.Stdin = bytes.NewReader(envelope)
	return command.Run() == nil
}
