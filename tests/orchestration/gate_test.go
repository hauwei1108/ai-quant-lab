package orchestration_test

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"regexp"
	"runtime"
	"sort"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/orchestration"
)

const contractBatch = "parent-child-orchestration-governance-20260808-contract-closure-1"

type fakeResolver struct {
	existing map[string]string
	errors   map[string]error
}

type stdinExpectedParentReportBinding struct {
	TaskID        string `json:"task_id"`
	ChildThreadID string `json:"child_thread_id"`
	FanoutBatchID string `json:"fanout_batch_id"`
	HandoffStatus string `json:"handoff_status"`
	HandoffPath   string `json:"handoff_path"`
	HandoffSHA256 string `json:"handoff_sha256"`
}

type stdinParentReportEnvelope struct {
	Report          json.RawMessage                  `json:"report"`
	ExpectedBinding stdinExpectedParentReportBinding `json:"expected_binding"`
	RepositoryRoot  string                           `json:"repository_root"`
}

type targetedTestContract struct {
	packagePath string
	sourcePath  string
	regex       string
	expected    []string
}

func TestTargetedTestContractsDiscoverExactNamesAndCounts(t *testing.T) {
	for _, contract := range []targetedTestContract{
		{
			packagePath: "./internal/orchestration",
			sourcePath:  "../../internal/orchestration/path_test.go",
			regex:       `^(TestResolveExistingFailsClosedWhenKnownReparseCannotReadlink|TestResolveExistingResolvesRelativeReparseTargetWithoutHostPrivilege)$`,
			expected:    []string{"TestResolveExistingFailsClosedWhenKnownReparseCannotReadlink", "TestResolveExistingResolvesRelativeReparseTargetWithoutHostPrivilege"},
		},
		{
			packagePath: "./tests/orchestration",
			sourcePath:  "../../tests/orchestration/gate_test.go",
			regex:       `^(TestRestoredHistoricalOSResolverSymlinkOrJunctionGroup|TestOSResolverResolvesJunctionTargetAndRejectsOutsideRepository|TestSchemaExtensionAndGoRejectWindowsComponentAliases)$`,
			expected:    []string{"TestRestoredHistoricalOSResolverSymlinkOrJunctionGroup", "TestOSResolverResolvesJunctionTargetAndRejectsOutsideRepository", "TestSchemaExtensionAndGoRejectWindowsComponentAliases"},
		},
	} {
		assertTargetedTestContract(t, contract)
	}
}

func assertTargetedTestContract(t *testing.T, contract targetedTestContract) {
	t.Helper()
	if len(contract.expected) == 0 {
		t.Fatal("targeted test contract must have a nonzero expected count")
	}
	matcher, err := regexp.Compile(contract.regex)
	if err != nil {
		t.Fatalf("compile anchored target regex: %v", err)
	}
	sourceNames := testFunctionNamesFromAST(t, contract.sourcePath, matcher)
	assertExactTargetNames(t, "AST source discovery", sourceNames, contract.expected)

	repositoryRoot, err := filepath.Abs(`../..`)
	if err != nil {
		t.Fatal(err)
	}
	command := exec.Command(goToolPath(), "test", "-list", contract.regex, contract.packagePath)
	command.Dir = repositoryRoot
	output, err := command.CombinedOutput()
	if err != nil {
		t.Fatalf("go test -list target discovery failed: %v output=%s", err, output)
	}
	if strings.Contains(strings.ToLower(string(output)), "no tests to run") {
		t.Fatalf("go test -list target discovery must reject no tests to run: %s", output)
	}
	listNames := make([]string, 0, len(contract.expected))
	for _, line := range strings.Split(string(output), "\n") {
		line = strings.TrimSpace(line)
		if matcher.MatchString(line) {
			listNames = append(listNames, line)
		}
	}
	assertExactTargetNames(t, "go test -list", listNames, contract.expected)
}

func testFunctionNamesFromAST(t *testing.T, sourcePath string, matcher *regexp.Regexp) []string {
	t.Helper()
	file, err := parser.ParseFile(token.NewFileSet(), sourcePath, nil, 0)
	if err != nil {
		t.Fatalf("parse test source %s: %v", sourcePath, err)
	}
	names := make([]string, 0)
	for _, declaration := range file.Decls {
		function, ok := declaration.(*ast.FuncDecl)
		if ok && function.Recv == nil && matcher.MatchString(function.Name.Name) {
			names = append(names, function.Name.Name)
		}
	}
	return names
}

func assertExactTargetNames(t *testing.T, source string, actual, expected []string) {
	t.Helper()
	actual = append([]string(nil), actual...)
	expected = append([]string(nil), expected...)
	sort.Strings(actual)
	sort.Strings(expected)
	if len(actual) == 0 || len(actual) != len(expected) || !reflect.DeepEqual(actual, expected) {
		t.Fatalf("%s target names=%v expected=%v", source, actual, expected)
	}
}

func goToolPath() string {
	name := "go"
	if runtime.GOOS == "windows" {
		name += ".exe"
	}
	return filepath.Join(runtime.GOROOT(), "bin", name)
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
		if len(requiredLine.FindAllStringSubmatch(string(content), -1)) == 0 {
			t.Fatalf("%s must contain at least one required_fields declaration", path)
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
		if !strings.Contains(string(content), "Draft202012Validator") {
			t.Fatalf("%s must require the executable Draft202012Validator extension", path)
		}
	}
}

func TestDevelopmentVerificationStagesKeepFastPathAndReleaseBoundary(t *testing.T) {
	checks := map[string][]string{
		"../../AGENTS.md": {
			"Development使用外部輕量Receipt",
			"Automation、Paper、Live、Risk、Broker、正式部署或實際排程",
		},
		"../../rules/platform-development-verification-stages.md": {
			"development",
			"milestone_verification",
			"operational_release",
			"Development Receipt",
			"report audit",
			"Operational QA",
		},
		"../../skills/platform-plan-execution/SKILL.md": {
			"platform-development-verification-stages.md",
			"platform-development-receipt.yaml",
			"不建立每個child的Repository Handoff",
		},
		"../../workflows/platform/plan-to-execution-model-separation.md": {
			"DEVELOPMENT_FAST_PATH",
			"MILESTONE／OPERATIONAL_STRICT_PATH",
			"platform-development-receipt.yaml",
		},
		"../../workspace/templates/platform-plan.yaml": {
			"verification_stage: development|milestone_verification|operational_release",
			"development_checks:",
			"milestone_checks:",
			"operational_checks:",
		},
		"../../workspace/templates/platform-development-receipt.yaml": {
			"verification_stage: development",
			"changed_paths:",
			"targeted_tests:",
			"blockers:",
		},
	}
	for path, required := range checks {
		content, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		for _, marker := range required {
			if !strings.Contains(string(content), marker) {
				t.Fatalf("%s缺少三階段治理標記%q", path, marker)
			}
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
	var parsedSchema map[string]any
	if err := json.Unmarshal(schema, &parsedSchema); err != nil {
		t.Fatal(err)
	}
	if parsedSchema["properties"].(map[string]any)["child_thread_id"].(map[string]any)["pattern"] == nil {
		t.Fatal("child_thread_id must use an executable JSON Schema pattern")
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

type executableSchemaExtensionCase struct {
	Name    string          `json:"name"`
	Payload json.RawMessage `json:"report"`
}

type executableSchemaExtensionResult struct {
	Name     string `json:"name"`
	Accepted bool   `json:"accepted"`
	Error    string `json:"error"`
}

func TestExecutableSchemaExtensionBatchResponseRejectsMalformedResponses(t *testing.T) {
	requested := []executableSchemaExtensionCase{{Name: "case-a"}}
	valid := `{"results":[{"name":"case-a","accepted":false,"error":"schema rejection"}]}`
	for _, test := range []struct {
		name   string
		output string
	}{
		{"missing_name", `{"results":[{"accepted":false,"error":"schema rejection"}]}`},
		{"missing_accepted", `{"results":[{"name":"case-a","error":"schema rejection"}]}`},
		{"missing_error", `{"results":[{"name":"case-a","accepted":false}]}`},
		{"unknown_top_level_field", `{"results":[{"name":"case-a","accepted":false,"error":"schema rejection"}],"extra":true}`},
		{"duplicate_top_level_field", `{"results":[{"name":"case-a","accepted":false,"error":"schema rejection"}],"results":[{"name":"case-a","accepted":false,"error":"schema rejection"}]}`},
		{"unknown_result_field", `{"results":[{"name":"case-a","accepted":false,"error":"schema rejection","extra":true}]}`},
		{"duplicate_result_field", `{"results":[{"name":"case-a","accepted":false,"accepted":false,"error":"schema rejection"}]}`},
		{"wrong_type", `{"results":[{"name":"case-a","accepted":"false","error":"schema rejection"}]}`},
		{"duplicate_result", `{"results":[{"name":"case-a","accepted":false,"error":"schema rejection"},{"name":"case-a","accepted":false,"error":"schema rejection"}]}`},
		{"unexpected_result", `{"results":[{"name":"other","accepted":false,"error":"schema rejection"}]}`},
		{"missing_result", `{"results":[]}`},
		{"empty_rejection_reason", `{"results":[{"name":"case-a","accepted":false,"error":""}]}`},
		{"trailing_json", valid + `{"results":[]}`},
		{"trailing_non_whitespace", valid + `not-json`},
	} {
		t.Run(test.name, func(t *testing.T) {
			if _, err := decodeExecutableSchemaExtensionBatchResponse(requested, []byte(test.output)); err == nil {
				t.Fatalf("malformed batch response %s must fail closed", test.name)
			}
		})
	}
}

func TestExecutableSchemaExtensionBatchResponseRejectsNullAndWrongScalarTypes(t *testing.T) {
	requested := []executableSchemaExtensionCase{{Name: "case-a"}}
	for _, test := range []struct {
		name  string
		field string
		value string
	}{
		{"name_null", "name", "null"},
		{"name_boolean", "name", "true"},
		{"name_number", "name", "1"},
		{"name_object", "name", "{}"},
		{"name_array", "name", "[]"},
		{"accepted_null", "accepted", "null"},
		{"accepted_string", "accepted", `"false"`},
		{"accepted_number", "accepted", "1"},
		{"accepted_object", "accepted", "{}"},
		{"accepted_array", "accepted", "[]"},
		{"error_null", "error", "null"},
		{"error_boolean", "error", "true"},
		{"error_number", "error", "1"},
		{"error_object", "error", "{}"},
		{"error_array", "error", "[]"},
	} {
		t.Run(test.name, func(t *testing.T) {
			output := `{"results":[{"name":"case-a","accepted":false,"error":"schema rejection"}]}`
			replacement := `"` + test.field + `":` + test.value
			output = strings.Replace(output, `"`+test.field+`":`+map[string]string{"name": `"case-a"`, "accepted": "false", "error": `"schema rejection"`}[test.field], replacement, 1)
			if _, err := decodeExecutableSchemaExtensionBatchResponse(requested, []byte(output)); err == nil {
				t.Fatalf("scalar response %s must fail closed", test.name)
			}
		})
	}
}

func decodeExactJSONObjectFields(decoder *json.Decoder, subject string) (map[string]json.RawMessage, error) {
	token, err := decoder.Token()
	if err != nil {
		return nil, fmt.Errorf("decode %s object start: %w", subject, err)
	}
	delimiter, ok := token.(json.Delim)
	if !ok || delimiter != '{' {
		return nil, fmt.Errorf("%s must be a JSON object", subject)
	}
	fields := make(map[string]json.RawMessage)
	for decoder.More() {
		token, err := decoder.Token()
		if err != nil {
			return nil, fmt.Errorf("decode %s field name: %w", subject, err)
		}
		name, ok := token.(string)
		if !ok {
			return nil, fmt.Errorf("%s field name must be a string", subject)
		}
		if _, duplicate := fields[name]; duplicate {
			return nil, fmt.Errorf("%s contains duplicate field %q", subject, name)
		}
		var value json.RawMessage
		if err := decoder.Decode(&value); err != nil {
			return nil, fmt.Errorf("decode %s field %q: %w", subject, name, err)
		}
		fields[name] = value
	}
	token, err = decoder.Token()
	if err != nil {
		return nil, fmt.Errorf("decode %s object end: %w", subject, err)
	}
	delimiter, ok = token.(json.Delim)
	if !ok || delimiter != '}' {
		return nil, fmt.Errorf("%s must end as a JSON object", subject)
	}
	return fields, nil
}

func decodeRequiredJSONString(raw json.RawMessage, field string) (string, error) {
	if bytes.Equal(bytes.TrimSpace(raw), []byte("null")) {
		return "", fmt.Errorf("batch result %s must be a non-null JSON string", field)
	}
	var value string
	if err := json.Unmarshal(raw, &value); err != nil {
		return "", fmt.Errorf("decode batch result %s: %w", field, err)
	}
	return value, nil
}

func decodeRequiredJSONBoolean(raw json.RawMessage, field string) (bool, error) {
	if bytes.Equal(bytes.TrimSpace(raw), []byte("null")) {
		return false, fmt.Errorf("batch result %s must be a non-null JSON boolean", field)
	}
	var value bool
	if err := json.Unmarshal(raw, &value); err != nil {
		return false, fmt.Errorf("decode batch result %s: %w", field, err)
	}
	return value, nil
}

func decodeExecutableSchemaExtensionBatchResponse(cases []executableSchemaExtensionCase, output []byte) (map[string]executableSchemaExtensionResult, error) {
	decoder := json.NewDecoder(bytes.NewReader(output))
	topLevel, err := decodeExactJSONObjectFields(decoder, "batch response")
	if err != nil {
		return nil, err
	}
	var trailing any
	if err := decoder.Decode(&trailing); err != io.EOF {
		if err == nil {
			return nil, errors.New("batch response contains trailing JSON value")
		}
		return nil, fmt.Errorf("batch response contains trailing non-whitespace output: %w", err)
	}
	resultsRaw, present := topLevel["results"]
	if !present || len(topLevel) != 1 {
		return nil, errors.New("batch response must contain exactly the results field")
	}
	if bytes.Equal(bytes.TrimSpace(resultsRaw), []byte("null")) {
		return nil, errors.New("batch response results must be an array")
	}
	var rawResults []json.RawMessage
	if err := json.Unmarshal(resultsRaw, &rawResults); err != nil {
		return nil, fmt.Errorf("decode batch response results: %w", err)
	}
	expected := make(map[string]struct{}, len(cases))
	for _, testCase := range cases {
		if testCase.Name == "" {
			return nil, errors.New("requested batch case name must not be empty")
		}
		if _, duplicate := expected[testCase.Name]; duplicate {
			return nil, fmt.Errorf("duplicate requested batch case %q", testCase.Name)
		}
		expected[testCase.Name] = struct{}{}
	}
	results := make(map[string]executableSchemaExtensionResult, len(rawResults))
	for _, rawResult := range rawResults {
		resultDecoder := json.NewDecoder(bytes.NewReader(rawResult))
		fields, err := decodeExactJSONObjectFields(resultDecoder, "batch result")
		if err != nil {
			return nil, err
		}
		var resultTrailing any
		if err := resultDecoder.Decode(&resultTrailing); err != io.EOF {
			if err == nil {
				return nil, errors.New("batch result contains trailing JSON value")
			}
			return nil, fmt.Errorf("batch result contains trailing non-whitespace output: %w", err)
		}
		if len(fields) != 3 {
			return nil, errors.New("batch result must contain exactly name, accepted, and error fields")
		}
		nameRaw, hasName := fields["name"]
		acceptedRaw, hasAccepted := fields["accepted"]
		errorRaw, hasError := fields["error"]
		if !hasName || !hasAccepted || !hasError {
			return nil, errors.New("batch result is missing a required field")
		}
		var result executableSchemaExtensionResult
		result.Name, err = decodeRequiredJSONString(nameRaw, "name")
		if err != nil {
			return nil, err
		}
		result.Accepted, err = decodeRequiredJSONBoolean(acceptedRaw, "accepted")
		if err != nil {
			return nil, err
		}
		result.Error, err = decodeRequiredJSONString(errorRaw, "error")
		if err != nil {
			return nil, err
		}
		if !result.Accepted && result.Error == "" {
			return nil, fmt.Errorf("rejected batch result %q must provide an error", result.Name)
		}
		if _, expectedName := expected[result.Name]; !expectedName {
			return nil, fmt.Errorf("batch response returned unexpected case %q", result.Name)
		}
		if _, duplicate := results[result.Name]; duplicate {
			return nil, fmt.Errorf("batch response returned duplicate case %q", result.Name)
		}
		results[result.Name] = result
	}
	if len(results) != len(expected) {
		return nil, fmt.Errorf("batch response returned %d cases, want %d", len(results), len(expected))
	}
	return results, nil
}

func validatesWithExecutableSchemaExtension(t *testing.T, payload []byte, binding orchestration.ExpectedParentReportBinding, repositoryRoot string) bool {
	t.Helper()
	results := validateExecutableSchemaExtensionBatch(t, []executableSchemaExtensionCase{{Name: "single", Payload: payload}}, binding, repositoryRoot)
	return results["single"].Accepted
}

func validateExecutableSchemaExtensionBatch(t *testing.T, cases []executableSchemaExtensionCase, binding orchestration.ExpectedParentReportBinding, repositoryRoot string) map[string]executableSchemaExtensionResult {
	t.Helper()
	if len(cases) == 0 {
		t.Fatal("executable Schema extension batch must contain at least one case")
	}
	caseNames := make(map[string]struct{}, len(cases))
	for _, testCase := range cases {
		if testCase.Name == "" {
			t.Fatal("executable Schema extension batch case name must not be empty")
		}
		if _, exists := caseNames[testCase.Name]; exists {
			t.Fatalf("duplicate executable Schema extension batch case %q", testCase.Name)
		}
		caseNames[testCase.Name] = struct{}{}
	}
	expected := map[string]string{
		"task_id": binding.TaskID, "child_thread_id": binding.ChildThreadID, "fanout_batch_id": binding.FanoutBatchID,
		"terminal_status": binding.HandoffStatus, "handoff_path": binding.HandoffPath, "handoff_sha256": binding.HandoffSHA256,
	}
	envelope, err := json.Marshal(map[string]any{"cases": cases, "expected_binding": expected, "repository_root": repositoryRoot})
	if err != nil {
		t.Fatal(err)
	}
	script := `
import json
import re
import sys
from pathlib import Path
from jsonschema import Draft202012Validator, FormatChecker

value = json.load(sys.stdin)
if set(value) != {"cases", "expected_binding", "repository_root"}:
    raise ValueError("invalid batch envelope")
checker = FormatChecker()
@checker.checks("thread_id")
def thread_id(item): return isinstance(item, str) and re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", item) is not None
@checker.checks("lowercase_hex_64")
def sha64(item): return isinstance(item, str) and re.fullmatch(r"[0-9a-f]{64}", item) is not None
@checker.checks("lowercase_hex_40")
def sha40(item): return isinstance(item, str) and re.fullmatch(r"[0-9a-f]{40}", item) is not None
@checker.checks("canonical_repository_relative_path")
def raw_path(item):
    if not isinstance(item, str) or re.fullmatch(r"[a-z0-9._/-]+", item) is None or ".." in item.split("/") or "//" in item or item.startswith("/"):
        return False
    reserved = {"con", "prn", "aux", "nul", "com1", "com2", "com3", "com4", "com5", "com6", "com7", "com8", "com9", "lpt1", "lpt2", "lpt3", "lpt4", "lpt5", "lpt6", "lpt7", "lpt8", "lpt9"}
    return all(not component.endswith((".", " ")) and component.split(".", 1)[0].lower() not in reserved for component in item.split("/"))

root = Path(value["repository_root"]).resolve()
schema = json.loads((root / "workspace" / "templates" / "platform-parent-report.yaml").read_text(encoding="utf-8"))
expected = value["expected_binding"]
validator = Draft202012Validator(schema, format_checker=checker)
def canonical(path):
    if not isinstance(path, str) or path != path.lower() or "\\" in path or ":" in path:
        return False
    try:
        return (root / path).resolve().relative_to(root).as_posix().lower() == path
    except ValueError:
        return False
def validate(report):
    errors = list(validator.iter_errors(report))
    if errors:
        return False, "schema: " + errors[0].message
    for key, expected_value in expected.items():
        if report.get(key) != expected_value:
            return False, "expected binding: " + key
    if report.get("commit_sha") != report.get("remote_sha"):
        return False, "commit/remote mismatch"
    paths = report.get("changed_paths", [])
    if len(paths) != len(set(paths)) or not all(canonical(path) for path in paths):
        return False, "noncanonical changed path"
    if not canonical(report.get("handoff_path")) or report["handoff_path"] not in paths:
        return False, "noncanonical or missing handoff path"
    digests = report.get("changed_files_sha256", [])
    if not all(canonical(item.get("path")) for item in digests):
        return False, "noncanonical digest path"
    digest_paths = [item["path"] for item in digests]
    if len(digest_paths) != len(set(digest_paths)) or set(digest_paths) != set(paths) - {report["handoff_path"]}:
        return False, "digest bijection"
    return True, ""

results = []
for case in value["cases"]:
    if set(case) != {"name", "report"} or not isinstance(case["name"], str):
        raise ValueError("invalid batch case")
    accepted, error = validate(case["report"])
    results.append({"name": case["name"], "accepted": accepted, "error": error})
json.dump({"results": results}, sys.stdout)
`
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	command := exec.CommandContext(ctx, "python", "-c", script)
	command.Stdin = bytes.NewReader(envelope)
	var stderr bytes.Buffer
	command.Stderr = &stderr
	output, err := command.Output()
	if err != nil {
		if ctx.Err() != nil {
			t.Fatalf("executable Schema extension batch exceeded bounded timeout: %v", ctx.Err())
		}
		t.Fatalf("executable Schema extension batch failed: %v stderr=%s", err, stderr.String())
	}
	results, err := decodeExecutableSchemaExtensionBatchResponse(cases, output)
	if err != nil {
		t.Fatalf("decode executable Schema extension batch result: %v output=%s", err, output)
	}
	if len(results) != len(caseNames) {
		t.Fatalf("executable Schema extension returned %d cases, want %d", len(results), len(caseNames))
	}
	return results
}

func copyParentReportSchemaTo(t *testing.T, repositoryRoot string) {
	t.Helper()
	schema, err := os.ReadFile(`../../workspace/templates/platform-parent-report.yaml`)
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(repositoryRoot, "workspace", "templates", "platform-parent-report.yaml")
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, schema, 0o600); err != nil {
		t.Fatal(err)
	}
}

func TestExecutableSchemaExtensionAndGoRejectInvalidThreadID(t *testing.T) {
	repositoryRoot, err := filepath.Abs(`../..`)
	if err != nil {
		t.Fatal(err)
	}
	binding := orchestration.ExpectedParentReportBinding{
		TaskID:        "finalize-orchestration-gate-contract",
		ChildThreadID: "019fe0dd-8fde-7693-8bee-645cee0fbb59",
		FanoutBatchID: "parent-child-orchestration-governance-20260808-final-contract-1",
		HandoffStatus: "complete",
		HandoffPath:   "workspace/handoffs/parent-child-orchestration-governance-1.0.5.md",
		HandoffSHA256: "498658d5d68bc74241b78ccc3c8fba02845c72a9436431bbd2fb4006e7849188",
	}
	report := orchestration.ParentReport{
		TaskID:             binding.TaskID,
		Status:             "ready_for_parent_fan_in",
		TerminalStatus:     "complete",
		ChildThreadID:      binding.ChildThreadID,
		FanoutBatchID:      binding.FanoutBatchID,
		ChangedPaths:       []string{"internal/orchestration/path.go", binding.HandoffPath},
		ChangedFilesSHA256: []orchestration.ChangedFileSHA256{{Path: "internal/orchestration/path.go", SHA256: strings.Repeat("a", 64)}},
		Tests:              []orchestration.ParentReportTest{{Command: "go test", Status: "passed", Evidence: "ok"}},
		Blockers:           []string{},
		HandoffPath:        binding.HandoffPath,
		HandoffSHA256:      binding.HandoffSHA256,
		CommitSHA:          strings.Repeat("c", 40),
		RemoteSHA:          strings.Repeat("c", 40),
		NextStep:           "parent fan-in",
	}
	report.ChildThreadID = "invalid-thread-id"
	payload, err := json.Marshal(report)
	if err != nil {
		t.Fatal(err)
	}
	pythonAccepted := validatesWithExecutableSchemaExtension(t, payload, binding, repositoryRoot)
	_, goErr := orchestration.DecodeAndValidateParentReport(payload, binding, repositoryRoot, orchestration.OSResolver{})
	if pythonAccepted || goErr == nil {
		t.Fatalf("Python extension=%t Go error=%v; invalid child_thread_id must be rejected", pythonAccepted, goErr)
	}
}

func TestExecutableSchemaExtensionAndGoHaveExactParityMatrix(t *testing.T) {
	repositoryRoot, err := filepath.Abs(`../..`)
	if err != nil {
		t.Fatal(err)
	}
	cases := []struct {
		name     string
		terminal string
		mutate   func(*orchestration.ParentReport)
		want     bool
	}{
		{"complete_valid", "complete", func(*orchestration.ParentReport) {}, true},
		{"invalid_child_thread_id", "complete", func(r *orchestration.ParentReport) { r.ChildThreadID = "invalid-thread-id" }, false},
		{"invalid_handoff_sha", "complete", func(r *orchestration.ParentReport) { r.HandoffSHA256 = strings.Repeat("g", 64) }, false},
		{"commit_remote_mismatch", "complete", func(r *orchestration.ParentReport) { r.RemoteSHA = strings.Repeat("d", 40) }, false},
		{"identity_binding_mismatch", "complete", func(r *orchestration.ParentReport) { r.TaskID = "other-task" }, false},
		{"uppercase_noncanonical_path", "complete", func(r *orchestration.ParentReport) { r.ChangedPaths[0] = "Internal/orchestration/path.go" }, false},
		{"backslash_noncanonical_path", "complete", func(r *orchestration.ParentReport) { r.ChangedFilesSHA256[0].Path = `internal\orchestration\path.go` }, false},
		{"missing_digest", "complete", func(r *orchestration.ParentReport) {
			r.ChangedPaths = append(r.ChangedPaths, "agents/platform-planner/agent.md")
		}, false},
		{"extra_digest", "complete", func(r *orchestration.ParentReport) {
			r.ChangedFilesSHA256 = append(r.ChangedFilesSHA256, orchestration.ChangedFileSHA256{Path: "agents/platform-planner/agent.md", SHA256: strings.Repeat("d", 64)})
		}, false},
		{"duplicate_digest_alias", "complete", func(r *orchestration.ParentReport) {
			r.ChangedFilesSHA256 = append(r.ChangedFilesSHA256, orchestration.ChangedFileSHA256{Path: "internal/orchestration/path.go", SHA256: strings.Repeat("d", 64)})
		}, false},
		{"blocked_no_change", "blocked", func(r *orchestration.ParentReport) {
			r.ChangedPaths = []string{r.HandoffPath}
			r.ChangedFilesSHA256 = []orchestration.ChangedFileSHA256{}
			r.Tests = []orchestration.ParentReportTest{}
			r.Blockers = []string{"frozen binding blocked"}
		}, true},
		{"blocked_null_tests", "blocked", func(r *orchestration.ParentReport) {
			r.ChangedPaths = []string{r.HandoffPath}
			r.ChangedFilesSHA256 = []orchestration.ChangedFileSHA256{}
			r.Tests = nil
			r.Blockers = []string{"frozen binding blocked"}
		}, false},
	}
	for _, test := range cases {
		t.Run(test.name, func(t *testing.T) {
			binding := executableBinding(test.terminal)
			report := executableReport(binding)
			test.mutate(&report)
			payload, err := json.Marshal(report)
			if err != nil {
				t.Fatal(err)
			}
			pythonAccepted := validatesWithExecutableSchemaExtension(t, payload, binding, repositoryRoot)
			_, goErr := orchestration.DecodeAndValidateParentReport(payload, binding, repositoryRoot, orchestration.OSResolver{})
			goAccepted := goErr == nil
			if pythonAccepted != goAccepted {
				t.Fatalf("Python extension=%t Go=%t error=%v", pythonAccepted, goAccepted, goErr)
			}
			if goAccepted != test.want {
				t.Fatalf("accepted=%t want=%t error=%v", goAccepted, test.want, goErr)
			}
		})
	}
}

func executableBinding(terminal string) orchestration.ExpectedParentReportBinding {
	return orchestration.ExpectedParentReportBinding{
		TaskID:        "finalize-orchestration-gate-contract",
		ChildThreadID: "019fe0dd-8fde-7693-8bee-645cee0fbb59",
		FanoutBatchID: "parent-child-orchestration-governance-20260808-final-contract-1",
		HandoffStatus: terminal,
		HandoffPath:   "workspace/handoffs/parent-child-orchestration-governance-1.0.5.md",
		HandoffSHA256: "498658d5d68bc74241b78ccc3c8fba02845c72a9436431bbd2fb4006e7849188",
	}
}

func executableReport(binding orchestration.ExpectedParentReportBinding) orchestration.ParentReport {
	return orchestration.ParentReport{
		TaskID:             binding.TaskID,
		Status:             "ready_for_parent_fan_in",
		TerminalStatus:     binding.HandoffStatus,
		ChildThreadID:      binding.ChildThreadID,
		FanoutBatchID:      binding.FanoutBatchID,
		ChangedPaths:       []string{"internal/orchestration/path.go", binding.HandoffPath},
		ChangedFilesSHA256: []orchestration.ChangedFileSHA256{{Path: "internal/orchestration/path.go", SHA256: strings.Repeat("a", 64)}},
		Tests:              []orchestration.ParentReportTest{{Command: "go test", Status: "passed", Evidence: "ok"}},
		Blockers:           []string{},
		HandoffPath:        binding.HandoffPath,
		HandoffSHA256:      binding.HandoffSHA256,
		CommitSHA:          strings.Repeat("c", 40),
		RemoteSHA:          strings.Repeat("c", 40),
		NextStep:           "parent fan-in",
	}
}

func TestExecutableExtensionAndOSResolverAcceptLowercaseReportPathForUppercasePhysicalFile(t *testing.T) {
	repositoryRoot := t.TempDir()
	if err := os.MkdirAll(filepath.Join(repositoryRoot, "skills", "platform-plan-execution"), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(repositoryRoot, "workspace", "handoffs"), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(repositoryRoot, "skills", "platform-plan-execution", "SKILL.md"), []byte("skill"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(repositoryRoot, "workspace", "handoffs", "child.md"), []byte("handoff"), 0o600); err != nil {
		t.Fatal(err)
	}
	copyParentReportSchemaTo(t, repositoryRoot)
	binding := orchestration.ExpectedParentReportBinding{
		TaskID:        "windows-canonical-test",
		ChildThreadID: "019fe0dd-8fde-7693-8bee-645cee0fbb59",
		FanoutBatchID: "windows-canonical-batch",
		HandoffStatus: "complete",
		HandoffPath:   "workspace/handoffs/child.md",
		HandoffSHA256: strings.Repeat("a", 64),
	}
	report := executableReport(binding)
	report.ChangedPaths = []string{"skills/platform-plan-execution/skill.md", binding.HandoffPath}
	report.ChangedFilesSHA256 = []orchestration.ChangedFileSHA256{{Path: "skills/platform-plan-execution/skill.md", SHA256: strings.Repeat("b", 64)}}
	payload, err := json.Marshal(report)
	if err != nil {
		t.Fatal(err)
	}
	if !validatesWithExecutableSchemaExtension(t, payload, binding, repositoryRoot) {
		t.Fatal("Python extension must accept canonical lowercase report path for uppercase physical filename")
	}
	if _, err := orchestration.DecodeAndValidateParentReport(payload, binding, repositoryRoot, orchestration.OSResolver{}); err != nil {
		t.Fatalf("Go OSResolver must accept canonical lowercase report path for uppercase physical filename: %v", err)
	}
}

func TestSchemaExtensionAndGoAcceptDotLeadingAndUnderscoreCanonicalPaths(t *testing.T) {
	repositoryRoot := t.TempDir()
	for _, path := range []string{
		".agents/skills/code-review/skill.md",
		"_name/file.md",
		"name.ext",
		"workspace/handoffs/child.md",
	} {
		physical := filepath.Join(repositoryRoot, filepath.FromSlash(path))
		if err := os.MkdirAll(filepath.Dir(physical), 0o700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(physical, []byte(path), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	copyParentReportSchemaTo(t, repositoryRoot)
	binding := orchestration.ExpectedParentReportBinding{
		TaskID:        "dot-leading-path-test",
		ChildThreadID: "019fe0dd-8fde-7693-8bee-645cee0fbb59",
		FanoutBatchID: "dot-leading-path-batch",
		HandoffStatus: "complete",
		HandoffPath:   "workspace/handoffs/child.md",
		HandoffSHA256: strings.Repeat("a", 64),
	}
	report := executableReport(binding)
	report.ChangedPaths = []string{".agents/skills/code-review/skill.md", "_name/file.md", "name.ext", binding.HandoffPath}
	report.ChangedFilesSHA256 = []orchestration.ChangedFileSHA256{
		{Path: ".agents/skills/code-review/skill.md", SHA256: strings.Repeat("b", 64)},
		{Path: "_name/file.md", SHA256: strings.Repeat("c", 64)},
		{Path: "name.ext", SHA256: strings.Repeat("d", 64)},
	}
	payload, err := json.Marshal(report)
	if err != nil {
		t.Fatal(err)
	}
	if !validatesWithExecutableSchemaExtension(t, payload, binding, repositoryRoot) {
		t.Fatal("Python extension must accept dot-leading and underscore canonical paths")
	}
	if _, err := orchestration.DecodeAndValidateParentReport(payload, binding, repositoryRoot, orchestration.OSResolver{}); err != nil {
		t.Fatalf("Go OSResolver must accept dot-leading and underscore canonical paths: %v", err)
	}
}

func TestSchemaExtensionAndGoRejectNonCanonicalPathForms(t *testing.T) {
	repositoryRoot := t.TempDir()
	for _, path := range []string{".agents/skill.md", "workspace/handoffs/child.md"} {
		physical := filepath.Join(repositoryRoot, filepath.FromSlash(path))
		if err := os.MkdirAll(filepath.Dir(physical), 0o700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(physical, []byte(path), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	copyParentReportSchemaTo(t, repositoryRoot)
	binding := orchestration.ExpectedParentReportBinding{
		TaskID:        "noncanonical-path-test",
		ChildThreadID: "019fe0dd-8fde-7693-8bee-645cee0fbb59",
		FanoutBatchID: "noncanonical-path-batch",
		HandoffStatus: "complete",
		HandoffPath:   "workspace/handoffs/child.md",
		HandoffSHA256: strings.Repeat("a", 64),
	}
	for _, invalid := range []string{".Agents/skill.md", `.agents\skill.md`, ".agents/skill.md:stream", "./.agents/skill.md", ".agents/../skill.md", ".agents//skill.md", "/.agents/skill.md", "../.agents/skill.md"} {
		report := executableReport(binding)
		report.ChangedPaths = []string{invalid, binding.HandoffPath}
		report.ChangedFilesSHA256 = []orchestration.ChangedFileSHA256{{Path: invalid, SHA256: strings.Repeat("b", 64)}}
		payload, err := json.Marshal(report)
		if err != nil {
			t.Fatal(err)
		}
		pythonAccepted := validatesWithExecutableSchemaExtension(t, payload, binding, repositoryRoot)
		_, goErr := orchestration.DecodeAndValidateParentReport(payload, binding, repositoryRoot, orchestration.OSResolver{})
		if pythonAccepted || goErr == nil {
			t.Fatalf("noncanonical path %q must be rejected by both validators; Python=%t Go=%v", invalid, pythonAccepted, goErr)
		}
	}
}

func TestRestoredHistoricalFanOutFailClosedGroups(t *testing.T) {
	base := historicalReadyPreflight()
	if !orchestration.EvaluateFanOutPreflight(base, resolver()).Allowed {
		t.Fatal("ready disjoint work must be allowed")
	}
	for _, mutate := range []func(*orchestration.FanOutPreflight){
		func(input *orchestration.FanOutPreflight) { input.MaxParallelChildren = 0 },
		func(input *orchestration.FanOutPreflight) { input.MaxParallelChildren = -1 },
		func(input *orchestration.FanOutPreflight) { input.MaxParallelChildren = 1 },
		func(input *orchestration.FanOutPreflight) { input.DependenciesSatisfied = false },
		func(input *orchestration.FanOutPreflight) { input.ParentReportTransport = "" },
		func(input *orchestration.FanOutPreflight) { input.WriteSets = [][]string{{"../outside"}} },
		func(input *orchestration.FanOutPreflight) {
			input.SharedContractRefs = [][]string{{"contracts/one.md"}, {"contracts/two.md"}, {"contracts/extra.md"}}
		},
	} {
		input := historicalReadyPreflight()
		mutate(&input)
		if orchestration.EvaluateFanOutPreflight(input, resolver()).Allowed {
			t.Fatal("historical fan-out failure case must fail closed")
		}
	}
}

func TestRestoredHistoricalPathResolverAndSharedReferenceGroups(t *testing.T) {
	if _, err := orchestration.CanonicalRepositoryPath(`C:\repo`, `..\outside`, resolver()); err == nil {
		t.Fatal("repository escape must fail closed")
	}
	unknown := fakeResolver{existing: map[string]string{`c:/repo`: `c:/repo`}, errors: map[string]error{`c:/repo/unknown`: errors.New("nearest ancestor unknown")}}
	if _, err := orchestration.CanonicalRepositoryPath(`C:\repo`, "unknown/file.go", unknown); err == nil {
		t.Fatal("nearest existing ancestor error must fail closed")
	}
	aliasResolver := fakeResolver{existing: map[string]string{
		`c:/repo`:                     `c:/repo`,
		`c:/repo/aliases`:             `c:/repo/contracts`,
		`c:/repo/contracts/schema.md`: `c:/repo/contracts/schema.md`,
	}}
	input := historicalReadyPreflight()
	input.SharedContractRefs = [][]string{{"aliases/schema.md"}, nil}
	input.SharedTemplateRefs = [][]string{nil, {"contracts/./schema.md"}}
	if orchestration.EvaluateFanOutPreflight(input, aliasResolver).Allowed {
		t.Fatal("cross-category shared canonical alias must fail closed")
	}
}

func TestDetectWriteSetConflictsRejectsFakeResolverAliasWithoutSkip(t *testing.T) {
	resolver := fakeResolver{existing: map[string]string{
		`c:/repo`:                  `c:/repo`,
		`c:/repo/alias`:            `c:/repo/real`,
		`c:/repo/real`:             `c:/repo/real`,
		`c:/repo/real/contract.md`: `c:/repo/real/contract.md`,
	}}
	conflict, err := orchestration.DetectWriteSetConflicts(`C:\repo`, []string{"alias/contract.md"}, []string{"real/contract.md"}, resolver)
	if err != nil {
		t.Fatalf("fake resolver alias must be evaluated through DetectWriteSetConflicts: %v", err)
	}
	if !conflict {
		t.Fatal("canonical alias write sets must conflict")
	}
}

func TestRestoredHistoricalOSResolverSymlinkOrJunctionGroup(t *testing.T) {
	root := t.TempDir()
	target := filepath.Join(root, "target")
	if err := os.Mkdir(target, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(target, "x.txt"), []byte("x"), 0o600); err != nil {
		t.Fatal(err)
	}
	alias := filepath.Join(root, "alias")
	createJunction(t, alias, target)
	conflict, err := orchestration.DetectWriteSetConflicts(root, []string{"alias/x.txt"}, []string{"target/x.txt"}, orchestration.OSResolver{})
	if err != nil || !conflict {
		t.Fatalf("OSResolver junction canonical conflict=%t err=%v", conflict, err)
	}
}

func TestOSResolverResolvesJunctionTargetAndRejectsOutsideRepository(t *testing.T) {
	root := t.TempDir()
	targetDir := filepath.Join(root, "target")
	if err := os.MkdirAll(filepath.Join(root, "links"), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(targetDir, 0o700); err != nil {
		t.Fatal(err)
	}
	targetFile := filepath.Join(targetDir, "x.txt")
	if err := os.WriteFile(targetFile, []byte("x"), 0o600); err != nil {
		t.Fatal(err)
	}

	junctionAlias := filepath.Join(root, "links", "junction")
	createJunction(t, junctionAlias, targetDir)
	resolved, exists, err := (orchestration.OSResolver{}).ResolveExisting(junctionAlias)
	if err != nil || !exists || !strings.EqualFold(filepath.Clean(resolved), filepath.Clean(targetDir)) {
		t.Fatalf("junction target resolved=%q exists=%t err=%v", resolved, exists, err)
	}
	conflict, err := orchestration.DetectWriteSetConflicts(root, []string{"links/junction/x.txt"}, []string{"target/x.txt"}, orchestration.OSResolver{})
	if err != nil || !conflict {
		t.Fatalf("junction canonical conflict=%t err=%v", conflict, err)
	}

	direct, exists, err := (orchestration.OSResolver{}).ResolveExisting(targetFile)
	if err != nil || !exists || !strings.EqualFold(filepath.Clean(direct), filepath.Clean(targetFile)) {
		t.Fatalf("ordinary file resolved=%q exists=%t err=%v", direct, exists, err)
	}

	outsideRoot := t.TempDir()
	outsideFile := filepath.Join(outsideRoot, "outside.txt")
	if err := os.WriteFile(outsideFile, []byte("outside"), 0o600); err != nil {
		t.Fatal(err)
	}
	outsideAlias := filepath.Join(root, "outside")
	createJunction(t, outsideAlias, outsideRoot)
	if _, err := orchestration.CanonicalRepositoryPath(root, "outside/outside.txt", orchestration.OSResolver{}); err == nil {
		t.Fatal("resolved target outside repository must fail closed")
	}

	brokenAlias := filepath.Join(root, "broken")
	createJunction(t, brokenAlias, filepath.Join(root, "missing-target"))
	if _, exists, err := (orchestration.OSResolver{}).ResolveExisting(brokenAlias); err == nil || exists {
		t.Fatalf("broken junction must fail closed: exists=%t err=%v", exists, err)
	}
}

func TestSchemaExtensionAndGoRejectWindowsComponentAliases(t *testing.T) {
	repositoryRoot, err := filepath.Abs(`../..`)
	if err != nil {
		t.Fatal(err)
	}
	binding := orchestration.ExpectedParentReportBinding{
		TaskID:        "windows-component-parity",
		ChildThreadID: "019fe0dd-8fde-7693-8bee-645cee0fbb59",
		FanoutBatchID: "windows-component-parity-batch",
		HandoffStatus: "complete",
		HandoffPath:   "workspace/handoffs/parent-child-orchestration-governance-1.0.9.md",
		HandoffSHA256: strings.Repeat("a", 64),
	}
	invalidAliases := []string{
		"file.", "file ",
		"con", "con.txt", "CON", "prn", "prn.txt", "aux", "aux.log", "nul", "nul.md",
		"com1", "com1.txt", "com2", "com2.txt", "com3", "com3.txt", "com4", "com4.txt", "com5", "com5.txt", "com6", "com6.txt", "com7", "com7.txt", "com8", "com8.txt", "com9", "com9.txt", "Com1.log",
		"lpt1", "lpt1.txt", "lpt2", "lpt2.txt", "lpt3", "lpt3.txt", "lpt4", "lpt4.txt", "lpt5", "lpt5.txt", "lpt6", "lpt6.txt", "lpt7", "lpt7.txt", "lpt8", "lpt8.txt", "lpt9", "lpt9.txt", "LPT1.log",
	}
	payloads := make(map[string][]byte, len(invalidAliases))
	batch := make([]executableSchemaExtensionCase, 0, len(invalidAliases))
	for _, invalid := range invalidAliases {
		report := executableReport(binding)
		report.ChangedPaths = []string{invalid, binding.HandoffPath}
		report.ChangedFilesSHA256 = []orchestration.ChangedFileSHA256{{Path: invalid, SHA256: strings.Repeat("b", 64)}}
		payload, err := json.Marshal(report)
		if err != nil {
			t.Fatal(err)
		}
		payloads[invalid] = payload
		batch = append(batch, executableSchemaExtensionCase{Name: invalid, Payload: payload})
	}
	pythonResults := validateExecutableSchemaExtensionBatch(t, batch, binding, repositoryRoot)
	for _, invalid := range invalidAliases {
		pythonResult, exists := pythonResults[invalid]
		if !exists {
			t.Fatalf("Windows component alias %q missing Python batch result", invalid)
		}
		payload := payloads[invalid]
		_, goErr := orchestration.DecodeAndValidateParentReport(payload, binding, repositoryRoot, orchestration.OSResolver{})
		if pythonResult.Accepted || goErr == nil {
			t.Fatalf("Windows component alias %q must be rejected by both validators; Python accepted=%t error=%q Go=%v", invalid, pythonResult.Accepted, pythonResult.Error, goErr)
		}
	}

	resolver := fakeResolver{existing: map[string]string{`c:/repo`: `c:/repo`}}
	if _, err := orchestration.DetectWriteSetConflicts(`C:\repo`, []string{"file"}, []string{"file."}, resolver); err == nil {
		t.Fatal("file and file-dot alias must fail closed")
	}
}

func createJunction(t *testing.T, alias, target string) {
	t.Helper()
	output, err := exec.Command("cmd", "/c", "mklink", "/J", alias, target).CombinedOutput()
	if err != nil {
		t.Fatalf("OSResolver integration requires a junction: %v output=%s", err, output)
	}
}

func TestRestoredHistoricalReportDigestBijectionGroup(t *testing.T) {
	for _, mutate := range []func(*orchestration.ParentReport){
		func(report *orchestration.ParentReport) { report.ChangedPaths[0] = "../outside.go" },
		func(report *orchestration.ParentReport) { report.ChangedFilesSHA256[0].Path = "../outside.go" },
		func(report *orchestration.ParentReport) { report.HandoffPath = "../outside.md" },
		func(report *orchestration.ParentReport) {
			report.ChangedPaths = append(report.ChangedPaths, "agents/extra.md")
		},
		func(report *orchestration.ParentReport) {
			report.ChangedFilesSHA256 = append(report.ChangedFilesSHA256, orchestration.ChangedFileSHA256{Path: "agents/extra.md", SHA256: strings.Repeat("d", 64)})
		},
		func(report *orchestration.ParentReport) {
			report.ChangedFilesSHA256 = append(report.ChangedFilesSHA256, orchestration.ChangedFileSHA256{Path: "internal/orchestration/path.go", SHA256: strings.Repeat("d", 64)})
		},
	} {
		report := validReport("complete")
		mutate(&report)
		payload, err := json.Marshal(report)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := orchestration.DecodeAndValidateParentReport(payload, expected("complete"), `C:\repo`, resolver()); err == nil {
			t.Fatal("path escape or digest bijection violation must fail closed")
		}
	}
}

func TestRestoredHistoricalSchemaFieldsAndGoTagsAreExact(t *testing.T) {
	content, err := os.ReadFile(`../../workspace/templates/platform-parent-report.yaml`)
	if err != nil {
		t.Fatal(err)
	}
	var schema map[string]any
	if err := json.Unmarshal(content, &schema); err != nil {
		t.Fatal(err)
	}
	expectedFields := parentReportFieldSet()
	required := schema["required"].([]any)
	properties := schema["properties"].(map[string]any)
	if len(required) != len(expectedFields) || len(properties) != len(expectedFields) {
		t.Fatal("schema required/properties must have the exact Parent Report field set")
	}
	typeOfReport := reflect.TypeOf(orchestration.ParentReport{})
	if typeOfReport.NumField() != len(expectedFields) {
		t.Fatal("Go ParentReport field count must equal schema fields")
	}
	for field := range expectedFields {
		if _, ok := properties[field]; !ok {
			t.Fatalf("schema missing field %s", field)
		}
	}
	requiredFields := map[string]bool{}
	for _, value := range required {
		field, ok := value.(string)
		if !ok || !expectedFields[field] || requiredFields[field] {
			t.Fatalf("schema required field is not exact: %v", value)
		}
		requiredFields[field] = true
	}
	if !reflect.DeepEqual(requiredFields, expectedFields) {
		t.Fatal("schema required fields must equal the Parent Report JSON tags")
	}
	for index := 0; index < typeOfReport.NumField(); index++ {
		field := typeOfReport.Field(index)
		name := field.Tag.Get("json")
		if !expectedFields[name] {
			t.Fatalf("Go JSON tag %q is not an exact schema field", name)
		}
	}
}

func TestExternalParentReportFromStdinEnvelopeUsesOSResolver(t *testing.T) {
	decoder := json.NewDecoder(os.Stdin)
	decoder.DisallowUnknownFields()
	var envelope stdinParentReportEnvelope
	if err := decoder.Decode(&envelope); err != nil {
		if errors.Is(err, io.EOF) {
			t.Skip("exact Parent Report stdin envelope not supplied")
		}
		t.Fatalf("decode exact Parent Report stdin envelope: %v", err)
	}
	var extra any
	if err := decoder.Decode(&extra); err != io.EOF {
		t.Fatal("exact Parent Report stdin envelope contains trailing JSON value")
	}
	binding := orchestration.ExpectedParentReportBinding{
		TaskID:        envelope.ExpectedBinding.TaskID,
		ChildThreadID: envelope.ExpectedBinding.ChildThreadID,
		FanoutBatchID: envelope.ExpectedBinding.FanoutBatchID,
		HandoffStatus: envelope.ExpectedBinding.HandoffStatus,
		HandoffPath:   envelope.ExpectedBinding.HandoffPath,
		HandoffSHA256: envelope.ExpectedBinding.HandoffSHA256,
	}
	if !validatesWithExecutableSchemaExtension(t, envelope.Report, binding, envelope.RepositoryRoot) {
		t.Fatal("exact stdin Parent Report must pass executable Draft 2020-12 extension")
	}
	if _, err := orchestration.DecodeAndValidateParentReport(envelope.Report, binding, envelope.RepositoryRoot, orchestration.OSResolver{}); err != nil {
		t.Fatalf("exact stdin Parent Report must pass OSResolver strict seam: %v", err)
	}
}

func historicalReadyPreflight() orchestration.FanOutPreflight {
	return orchestration.FanOutPreflight{
		RepositoryRoot:        `C:\repo`,
		DependenciesSatisfied: true,
		WriteSets:             [][]string{{"agents/first.md"}, {"skills/second.md"}},
		ParentReportTransport: "native_subagent_return",
		MaxParallelChildren:   2,
	}
}

func parentReportFieldSet() map[string]bool {
	return map[string]bool{"task_id": true, "status": true, "terminal_status": true, "child_thread_id": true, "fanout_batch_id": true, "changed_paths": true, "changed_files_sha256": true, "tests": true, "blockers": true, "handoff_path": true, "handoff_sha256": true, "commit_sha": true, "remote_sha": true, "next_step": true}
}
