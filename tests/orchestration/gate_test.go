package orchestration_test

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"strings"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/orchestration"
)

func TestRepositoryEscape(t *testing.T) {
	resolver := fakeResolver{existing: map[string]string{
		`c:/repo`: `c:/repo`,
	}}

	_, err := orchestration.CanonicalRepositoryPath(`C:\repo`, `..\outside`, resolver)
	if err == nil {
		t.Fatal("預期Repository escape被拒絕")
	}
}

func TestPhaseContractFanOutAndFanIn(t *testing.T) {
	resolver := fakeResolver{existing: map[string]string{`c:/repo`: `c:/repo`}}
	in := readyPreflight()
	in.MaxParallelChildren = 2
	if !orchestration.EvaluateFanOutPreflight(in, resolver).Allowed {
		t.Fatal("fan-out不應要求終態報告")
	}
	for _, limit := range []int{0, -1, 1} {
		in.MaxParallelChildren = limit
		if orchestration.EvaluateFanOutPreflight(in, resolver).Allowed {
			t.Fatalf("MaxParallelChildren=%d 必須阻擋", limit)
		}
	}
	if orchestration.EvaluateFanInVerification(orchestration.FanInVerification{ExpectedChildCount: 1}, nil).Allowed {
		t.Fatal("fan-in缺少終態證據必須阻擋")
	}
}

func TestFanInBindsTerminalStatusAndCompleteEvidence(t *testing.T) {
	resolver := fakeResolver{existing: map[string]string{`c:/repo`: `c:/repo`}}
	report := validParentReport()
	data, err := json.Marshal(report)
	if err != nil {
		t.Fatal(err)
	}
	input := orchestration.FanInVerification{
		RepositoryRoot:     `C:\repo`,
		ExpectedChildCount: 1,
		HandoffStatuses:    []string{"complete"},
		ParentReports:      [][]byte{data},
	}
	if !orchestration.EvaluateFanInVerification(input, resolver).Allowed {
		t.Fatal("完整且綁定的終態證據應可fan-in")
	}
	report.TerminalStatus = "blocked"
	data, _ = json.Marshal(report)
	input.ParentReports = [][]byte{data}
	if orchestration.EvaluateFanInVerification(input, resolver).Allowed {
		t.Fatal("Handoff 與Report的terminal status不一致必須阻擋")
	}
	report = validParentReport()
	report.Tests[0].Status = "failed"
	if err := orchestration.ValidateParentReport(report, "complete"); err == nil {
		t.Fatal("complete但測試失敗必須拒絕")
	}
}

func TestDecodeAndValidateParentReportIsStrictAndBindsEveryPath(t *testing.T) {
	report := validParentReport()
	report.ChangedPaths = []string{"internal/orchestration/path.go", "workspace/handoffs/example.md"}
	report.ChangedFilesSHA256 = []orchestration.ChangedFileSHA256{{Path: "internal/orchestration/path.go", SHA256: strings.Repeat("a", 64)}}
	bytes, _ := json.Marshal(report)
	if _, err := orchestration.DecodeAndValidateParentReport(bytes, "complete", `C:\repo`, fakeResolver{existing: map[string]string{`c:/repo`: `c:/repo`}}); err != nil {
		t.Fatalf("合法JSON失敗：%v", err)
	}
	if _, err := orchestration.DecodeAndValidateParentReport(append(bytes, []byte(" {}")...), "complete", `C:\repo`, fakeResolver{existing: map[string]string{`c:/repo`: `c:/repo`}}); err == nil {
		t.Fatal("trailing value必須拒絕")
	}
	if _, err := orchestration.DecodeAndValidateParentReport([]byte(`{"unknown":true}`), "complete", `C:\repo`, fakeResolver{existing: map[string]string{`c:/repo`: `c:/repo`}}); err == nil {
		t.Fatal("unknown field必須拒絕")
	}
}

func TestOSResolverRealRepositoryPath(t *testing.T) {
	root := t.TempDir()
	if err := os.WriteFile(filepath.Join(root, "x.txt"), []byte("x"), 0o600); err != nil {
		t.Fatal(err)
	}
	if got, err := orchestration.CanonicalRepositoryPath(root, "x.txt", orchestration.OSResolver{}); err != nil || got != "x.txt" {
		t.Fatalf("got=%q err=%v", got, err)
	}
}

func TestOSResolverSymlinkOrJunctionIntegration(t *testing.T) {
	root := t.TempDir()
	target := filepath.Join(root, "target")
	if err := os.Mkdir(target, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(target, "x.txt"), []byte("x"), 0o600); err != nil {
		t.Fatal(err)
	}
	alias := filepath.Join(root, "alias")
	if err := os.Symlink(target, alias); err != nil {
		t.Skipf("環境不允許建立symlink/junction：%v；仍由deterministic Resolver案例覆蓋", err)
	}
	conflict, err := orchestration.DetectWriteSetConflicts(root, []string{"alias/x.txt"}, []string{"target/x.txt"}, orchestration.OSResolver{})
	if err != nil || !conflict {
		t.Fatalf("symlink canonical conflict=%v err=%v", conflict, err)
	}
}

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
	result := make([]rune, 0, len(path))
	for _, value := range path {
		if value == '\\' {
			value = '/'
		}
		if value >= 'A' && value <= 'Z' {
			value += 'a' - 'A'
		}
		result = append(result, value)
	}
	return string(result)
}

func TestDetectWriteSetConflictsUsesCanonicalComponentPaths(t *testing.T) {
	resolver := fakeResolver{existing: map[string]string{
		`c:/repo`:                     `c:/repo`,
		`c:/repo/alias`:               `c:/repo/actual`,
		`c:/repo/actual/file.go`:      `c:/repo/actual/file.go`,
		`c:/repo/a/b`:                 `c:/repo/a/b`,
		`c:/repo/a/beta`:              `c:/repo/a/beta`,
		`c:/repo/workspace/templates`: `c:/repo/workspace/templates`,
	}}

	tests := []struct {
		name  string
		left  []string
		right []string
		want  bool
	}{
		{name: "exact_path_overlap", left: []string{`workspace/templates/plan.yaml`}, right: []string{`workspace/templates/plan.yaml`}, want: true},
		{name: "ancestor_descendant_overlap", left: []string{`workspace/templates`}, right: []string{`workspace/templates/plan.yaml`}, want: true},
		{name: "windows_case_separator_dot_alias", left: []string{`A\\B\\.\\`}, right: []string{`a/b`}, want: true},
		{name: "symlink_or_junction_alias", left: []string{`ALIAS\\file.go\\`}, right: []string{`actual/file.go`}, want: true},
		{name: "component_boundary_a_b_vs_a_beta", left: []string{`a/b`}, right: []string{`a/beta`}, want: false},
	}

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			got, err := orchestration.DetectWriteSetConflicts(`C:\repo`, test.left, test.right, resolver)
			if err != nil {
				t.Fatalf("衝突檢查失敗：%v", err)
			}
			if got != test.want {
				t.Fatalf("衝突=%v，預期=%v", got, test.want)
			}
		})
	}
}

func TestNearestExistingAncestorUnknown(t *testing.T) {
	resolver := fakeResolver{
		existing: map[string]string{`c:/repo`: `c:/repo`},
		errors:   map[string]error{`c:/repo/unknown`: errors.New("無法解析junction")},
	}

	_, err := orchestration.DetectWriteSetConflicts(`C:\repo`, []string{`unknown/file.go`}, []string{`other/file.go`}, resolver)
	if err == nil {
		t.Fatal("預期最近既有祖先未知時fail closed")
	}
}

func TestValidateParentReportAcceptsCompleteBoundReport(t *testing.T) {
	report := validParentReport()
	if err := orchestration.ValidateParentReport(report, "complete"); err != nil {
		t.Fatalf("完整Parent Report不應失敗：%v", err)
	}
}

func TestValidateParentReportRejectsMissingFieldsAndBrokenBindings(t *testing.T) {
	tests := []struct {
		name          string
		mutate        func(*orchestration.ParentReport)
		handoffStatus string
	}{
		{name: "incomplete_parent_report_field", mutate: func(report *orchestration.ParentReport) { report.HandoffSHA256 = "" }, handoffStatus: "complete"},
		{name: "terminal_status_mismatch", mutate: func(report *orchestration.ParentReport) { report.TerminalStatus = "blocked" }, handoffStatus: "complete"},
		{name: "invalid_thread_id_format", mutate: func(report *orchestration.ParentReport) { report.ChildThreadID = "not-a-thread-id" }, handoffStatus: "complete"},
		{name: "invalid digest", mutate: func(report *orchestration.ParentReport) { report.ChangedFilesSHA256[0].SHA256 = "not-a-digest" }, handoffStatus: "complete"},
		{name: "remote not bound to commit", mutate: func(report *orchestration.ParentReport) { report.RemoteSHA = strings.Repeat("d", 40) }, handoffStatus: "complete"},
		{name: "complete with not run test", mutate: func(report *orchestration.ParentReport) { report.Tests[0].Status = "not_run" }, handoffStatus: "complete"},
	}

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			report := validParentReport()
			test.mutate(&report)
			if err := orchestration.ValidateParentReport(report, test.handoffStatus); err == nil {
				t.Fatal("預期無效Parent Report被拒絕")
			}
		})
	}
}

func TestDecodeAndValidateParentReportRejectsEscapesAndBrokenDigestBijection(t *testing.T) {
	resolver := fakeResolver{existing: map[string]string{`c:/repo`: `c:/repo`}}
	tests := []struct {
		name   string
		mutate func(*orchestration.ParentReport)
	}{
		{name: "changed path repository escape", mutate: func(r *orchestration.ParentReport) { r.ChangedPaths[0] = "../outside.go" }},
		{name: "hash path repository escape", mutate: func(r *orchestration.ParentReport) { r.ChangedFilesSHA256[0].Path = "../outside.go" }},
		{name: "handoff path repository escape", mutate: func(r *orchestration.ParentReport) { r.HandoffPath = "../outside.md" }},
		{name: "missing non handoff digest", mutate: func(r *orchestration.ParentReport) { r.ChangedPaths = append(r.ChangedPaths, "agents/extra.md") }},
		{name: "extra digest", mutate: func(r *orchestration.ParentReport) {
			r.ChangedFilesSHA256 = append(r.ChangedFilesSHA256, orchestration.ChangedFileSHA256{Path: "agents/extra.md", SHA256: strings.Repeat("d", 64)})
		}},
		{name: "duplicate digest alias", mutate: func(r *orchestration.ParentReport) {
			r.ChangedFilesSHA256 = append(r.ChangedFilesSHA256, orchestration.ChangedFileSHA256{Path: "internal\\orchestration\\.\\path.go", SHA256: strings.Repeat("d", 64)})
		}},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			report := validParentReport()
			test.mutate(&report)
			data, _ := json.Marshal(report)
			if _, err := orchestration.DecodeAndValidateParentReport(data, "complete", `C:\repo`, resolver); err == nil {
				t.Fatal("無效的報告路徑或雜湊雙射必須拒絕")
			}
		})
	}
}

func validParentReport() orchestration.ParentReport {
	return orchestration.ParentReport{
		TaskID:         "implement-executable-orchestration-gate",
		Status:         "ready_for_parent_fan_in",
		TerminalStatus: "complete",
		ChildThreadID:  "019fe0dd-8fde-7693-8bee-645cee0fbb59",
		FanoutBatchID:  "parent-child-orchestration-governance-20260808-executable-1",
		ChangedPaths:   []string{"internal/orchestration/path.go", "workspace/handoffs/example.md"},
		ChangedFilesSHA256: []orchestration.ChangedFileSHA256{{
			Path:   "internal/orchestration/path.go",
			SHA256: strings.Repeat("a", 64),
		}},
		Tests:         []orchestration.ParentReportTest{{Command: "go test", Status: "passed", Evidence: "ok"}},
		Blockers:      []string{},
		HandoffPath:   "workspace/handoffs/example.md",
		HandoffSHA256: strings.Repeat("b", 64),
		CommitSHA:     strings.Repeat("c", 40),
		RemoteSHA:     strings.Repeat("c", 40),
		NextStep:      "父Thread驗證fan-in",
	}
}

func TestEvaluateFanOutPreflightFailsClosedAndAllowsOnlyDisjointReadyWork(t *testing.T) {
	resolver := fakeResolver{existing: map[string]string{`c:/repo`: `c:/repo`}}
	tests := []struct {
		name  string
		input orchestration.FanOutPreflight
		want  bool
	}{
		{name: "dependency_unsatisfied", input: readyPreflight(), want: false},
		{name: "shared_contract_registry_template", input: readyPreflight(), want: false},
		{name: "missing transport", input: readyPreflight(), want: false},
		{name: "disjoint_paths_no_shared_resource_all_dependencies_met", input: readyPreflight(), want: true},
	}
	tests[0].input.DependenciesSatisfied = false
	tests[1].input.SharedContractRefs = [][]string{{"workspace/templates/platform-parent-report.yaml"}, {"workspace/templates/platform-parent-report.yaml"}}
	tests[2].input.ParentReportTransport = ""

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			result := orchestration.EvaluateFanOutPreflight(test.input, resolver)
			if result.Allowed != test.want {
				t.Fatalf("Allowed=%v，預期=%v，reasons=%v", result.Allowed, test.want, result.Reasons)
			}
		})
	}
}

func TestFanOutFailsClosedForUnverifiableSingleChildOrExtraSharedReference(t *testing.T) {
	resolver := fakeResolver{existing: map[string]string{`c:/repo`: `c:/repo`}}
	in := readyPreflight()
	in.WriteSets = [][]string{{"agents/first.md"}}
	in.MaxParallelChildren = 1
	in.RepositoryRoot = ""
	if orchestration.EvaluateFanOutPreflight(in, resolver).Allowed {
		t.Fatal("單一child的write set仍必須canonical驗證")
	}
	in = readyPreflight()
	in.SharedContractRefs = [][]string{{"contracts/one.md"}, {"contracts/two.md"}, {"contracts/extra.md"}}
	if orchestration.EvaluateFanOutPreflight(in, resolver).Allowed {
		t.Fatal("無法歸屬child的shared reference必須阻擋")
	}
}

func TestSharedReferencesUseOneCanonicalResolverAcrossCategories(t *testing.T) {
	resolver := fakeResolver{existing: map[string]string{
		`c:/repo`:                     `c:/repo`,
		`c:/repo/aliases`:             `c:/repo/contracts`,
		`c:/repo/contracts/schema.md`: `c:/repo/contracts/schema.md`,
	}}
	in := readyPreflight()
	in.SharedContractRefs = [][]string{{"aliases/schema.md"}, nil}
	in.SharedTemplateRefs = [][]string{nil, {"contracts/./schema.md"}}
	if orchestration.EvaluateFanOutPreflight(in, resolver).Allowed {
		t.Fatal("跨child、跨分類的canonical alias必須阻擋")
	}
}

func readyPreflight() orchestration.FanOutPreflight {
	return orchestration.FanOutPreflight{
		RepositoryRoot:        `C:\repo`,
		DependenciesSatisfied: true,
		WriteSets:             [][]string{{"agents/first.md"}, {"skills/second.md"}},
		ParentReportTransport: "native_subagent_return",
		MaxParallelChildren:   2,
	}
}

func TestParentReportTemplateDeclaresEveryValidatorField(t *testing.T) {
	content, err := os.ReadFile(`../../workspace/templates/platform-parent-report.yaml`)
	if err != nil {
		t.Fatalf("無法讀取Parent Report template：%v", err)
	}
	var schema map[string]any
	if err := json.Unmarshal(content, &schema); err != nil {
		t.Fatalf("schema不是JSON：%v", err)
	}
	required, ok := schema["required"].([]any)
	if !ok {
		t.Fatal("schema缺少required")
	}
	properties, ok := schema["properties"].(map[string]any)
	if !ok {
		t.Fatal("schema缺少properties")
	}
	expected := []string{
		"task_id", "status", "terminal_status", "child_thread_id", "fanout_batch_id",
		"changed_paths", "changed_files_sha256", "tests", "blockers", "handoff_path",
		"handoff_sha256", "commit_sha", "remote_sha", "next_step",
	}
	requiredSet := map[string]bool{}
	for _, item := range required {
		field, ok := item.(string)
		if !ok {
			t.Fatal("schema required含非字串值")
		}
		requiredSet[field] = true
	}
	for _, field := range expected {
		if _, ok := properties[field]; !ok {
			t.Fatalf("template缺少直接型別化欄位：%s", field)
		}
		if !requiredSet[field] {
			t.Fatalf("template required缺少欄位：%s", field)
		}
	}
	if len(requiredSet) != len(expected) || len(properties) != len(expected) {
		t.Fatalf("required/properties不精確：%d/%d", len(requiredSet), len(properties))
	}
	if schema["type"] != "object" {
		t.Fatal("schema root type必須是object")
	}
	if schema["additionalProperties"] != false {
		t.Fatal("schema必須拒絕未知欄位")
	}
	status, ok := properties["status"].(map[string]any)
	if !ok || status["type"] != "string" {
		t.Fatal("status schema型別錯誤")
	}
	if _, ok := status["enum"].([]any); !ok {
		t.Fatal("status schema必須定義enum")
	}
	if handoff, ok := properties["handoff_sha256"].(map[string]any); !ok || handoff["format"] != "lowercase_hex_64" {
		t.Fatal("handoff_sha256 schema format錯誤")
	}
	if _, ok := schema["x-invariants"].([]any); !ok {
		t.Fatal("schema必須定義invariants")
	}
}

func TestRequiredFieldSetsAreExactAcrossAllTemplates(t *testing.T) {
	expected := []string{
		"task_id", "status", "terminal_status", "child_thread_id", "fanout_batch_id",
		"changed_paths", "changed_files_sha256", "tests", "blockers", "handoff_path",
		"handoff_sha256", "commit_sha", "remote_sha", "next_step",
	}
	paths := []string{
		"../../workspace/templates/platform-plan.yaml",
		"../../workspace/templates/platform-execution-handoff.md",
	}
	requiredLine := regexp.MustCompile(`(?m)^\s*required_fields:\s*\[([^\]]+)\]`)
	for _, path := range paths {
		content, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		matches := requiredLine.FindAllStringSubmatch(string(content), -1)
		if len(matches) == 0 {
			t.Fatalf("%s缺少required_fields", path)
		}
		for _, match := range matches {
			got := strings.Split(strings.ReplaceAll(match[1], " ", ""), ",")
			if !reflect.DeepEqual(got, expected) {
				t.Fatalf("%s required_fields不一致：%v", path, got)
			}
		}
	}
}

func TestParentReportStructUsesTemplateFieldNames(t *testing.T) {
	typeOfReport := reflect.TypeOf(orchestration.ParentReport{})
	for field, want := range map[string]string{
		"TaskID": "task_id", "Status": "status", "TerminalStatus": "terminal_status",
		"ChildThreadID": "child_thread_id", "FanoutBatchID": "fanout_batch_id",
		"ChangedPaths": "changed_paths", "ChangedFilesSHA256": "changed_files_sha256",
		"Tests": "tests", "Blockers": "blockers", "HandoffPath": "handoff_path",
		"HandoffSHA256": "handoff_sha256", "CommitSHA": "commit_sha",
		"RemoteSHA": "remote_sha", "NextStep": "next_step",
	} {
		value, ok := typeOfReport.FieldByName(field)
		if !ok || value.Tag.Get("json") != want {
			t.Fatalf("%s沒有對應template欄位%s", field, want)
		}
	}
}
