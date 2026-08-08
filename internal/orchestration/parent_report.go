package orchestration

import (
	"errors"
	"strings"
)

// ChangedFileSHA256 綁定非Handoff變更檔與其完整SHA-256。
type ChangedFileSHA256 struct {
	Path   string `json:"path"`
	SHA256 string `json:"sha256"`
}

// ParentReportTest 是External Parent Report的一項可驗證測試結果。
type ParentReportTest struct {
	Command  string `json:"command"`
	Status   string `json:"status"`
	Evidence string `json:"evidence"`
}

// ParentReport 是Handoff封存後傳給父Thread的完整結構化終態通知。
type ParentReport struct {
	TaskID             string              `json:"task_id"`
	Status             string              `json:"status"`
	TerminalStatus     string              `json:"terminal_status"`
	ChildThreadID      string              `json:"child_thread_id"`
	FanoutBatchID      string              `json:"fanout_batch_id"`
	ChangedPaths       []string            `json:"changed_paths"`
	ChangedFilesSHA256 []ChangedFileSHA256 `json:"changed_files_sha256"`
	Tests              []ParentReportTest  `json:"tests"`
	Blockers           []string            `json:"blockers"`
	HandoffPath        string              `json:"handoff_path"`
	HandoffSHA256      string              `json:"handoff_sha256"`
	CommitSHA          string              `json:"commit_sha"`
	RemoteSHA          string              `json:"remote_sha"`
	NextStep           string              `json:"next_step"`
}

// ValidateParentReport 驗證External Parent Report是否可供父Thread進行fan-in。
// handoffStatus是封存Handoff唯一的canonical status；不一致或未知均fail closed。
func ValidateParentReport(report ParentReport, handoffStatus string) error {
	if blank(report.TaskID) || report.Status != "ready_for_parent_fan_in" || !isThreadID(report.ChildThreadID) || blank(report.FanoutBatchID) {
		return errors.New("Parent Report必要識別欄位無效")
	}
	if !isTerminalStatus(report.TerminalStatus) || report.TerminalStatus != handoffStatus {
		return errors.New("terminal_status必須等於Handoff canonical status")
	}
	if len(report.ChangedPaths) == 0 || len(report.ChangedFilesSHA256) == 0 || len(report.Tests) == 0 {
		return errors.New("Parent Report必須包含變更路徑、雜湊與測試")
	}

	paths := make(map[string]struct{}, len(report.ChangedPaths))
	for _, path := range report.ChangedPaths {
		if blank(path) {
			return errors.New("changed_paths含空值")
		}
		paths[path] = struct{}{}
	}
	digests := make(map[string]struct{}, len(report.ChangedFilesSHA256))
	for _, changed := range report.ChangedFilesSHA256 {
		if blank(changed.Path) || !isLowerHex(changed.SHA256, 64) {
			return errors.New("changed_files_sha256格式無效")
		}
		if changed.Path == report.HandoffPath {
			return errors.New("Handoff不得自我記錄SHA-256")
		}
		if _, found := paths[changed.Path]; !found {
			return errors.New("變更檔雜湊未對應changed_paths")
		}
		if _, duplicate := digests[changed.Path]; duplicate {
			return errors.New("變更檔雜湊路徑重複")
		}
		digests[changed.Path] = struct{}{}
	}
	for _, test := range report.Tests {
		if blank(test.Command) || !isTestStatus(test.Status) || blank(test.Evidence) {
			return errors.New("tests項目格式無效")
		}
	}
	if report.TerminalStatus == "complete" && len(report.Blockers) != 0 {
		return errors.New("complete Parent Report不得含blockers")
	}
	for _, blocker := range report.Blockers {
		if blank(blocker) {
			return errors.New("blockers含空值")
		}
	}
	if blank(report.HandoffPath) || !isLowerHex(report.HandoffSHA256, 64) || !isLowerHex(report.CommitSHA, 40) || !isLowerHex(report.RemoteSHA, 40) || report.CommitSHA != report.RemoteSHA || blank(report.NextStep) {
		return errors.New("Handoff、commit或下一步欄位無效")
	}
	return nil
}

func blank(value string) bool {
	return strings.TrimSpace(value) == ""
}

func isTerminalStatus(value string) bool {
	switch value {
	case "complete", "blocked", "needs_scope_change", "needs_verification":
		return true
	default:
		return false
	}
}

func isTestStatus(value string) bool {
	switch value {
	case "passed", "failed", "not_run":
		return true
	default:
		return false
	}
}

func isThreadID(value string) bool {
	parts := strings.Split(value, "-")
	lengths := []int{8, 4, 4, 4, 12}
	if len(parts) != len(lengths) {
		return false
	}
	for index, part := range parts {
		if !isLowerHex(part, lengths[index]) {
			return false
		}
	}
	return true
}

func isLowerHex(value string, length int) bool {
	if len(value) != length {
		return false
	}
	for _, character := range value {
		if !(character >= '0' && character <= '9') && !(character >= 'a' && character <= 'f') {
			return false
		}
	}
	return true
}
