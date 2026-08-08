package orchestration_test

import (
	"errors"
	"os"
	"reflect"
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
		{name: "missing_terminal_parent_report", input: readyPreflight(), want: false},
		{name: "disjoint_paths_no_shared_resource_all_dependencies_met", input: readyPreflight(), want: true},
	}
	tests[0].input.DependenciesSatisfied = false
	tests[1].input.SharedContractRefs = [][]string{{"workspace/templates/platform-parent-report.yaml"}, {"workspace/templates/platform-parent-report.yaml"}}
	tests[2].input.ParentReportTransport = ""
	tests[3].input.TerminalParentReportPresent = false

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			result := orchestration.EvaluateFanOutPreflight(test.input, resolver)
			if result.Allowed != test.want {
				t.Fatalf("Allowed=%v，預期=%v，reasons=%v", result.Allowed, test.want, result.Reasons)
			}
		})
	}
}

func readyPreflight() orchestration.FanOutPreflight {
	return orchestration.FanOutPreflight{
		RepositoryRoot:              `C:\repo`,
		DependenciesSatisfied:       true,
		WriteSets:                   [][]string{{"agents/first.md"}, {"skills/second.md"}},
		ParentReportTransport:       "native_subagent_return",
		TerminalParentReportPresent: true,
	}
}

func TestParentReportTemplateDeclaresEveryValidatorField(t *testing.T) {
	content, err := os.ReadFile(`../../workspace/templates/platform-parent-report.yaml`)
	if err != nil {
		t.Fatalf("無法讀取Parent Report template：%v", err)
	}
	text := string(content)
	for _, field := range []string{
		"task_id", "status", "terminal_status", "child_thread_id", "fanout_batch_id",
		"changed_paths", "changed_files_sha256", "tests", "blockers", "handoff_path",
		"handoff_sha256", "commit_sha", "remote_sha", "next_step",
	} {
		if !strings.Contains(text, field+":") {
			t.Fatalf("template缺少直接型別化欄位：%s", field)
		}
	}
	for _, marker := range []string{"type: object", "type: array", "format: lowercase_hex_64", "format: lowercase_hex_40", "equals_field: commit_sha"} {
		if !strings.Contains(text, marker) {
			t.Fatalf("template缺少結構契約：%s", marker)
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
