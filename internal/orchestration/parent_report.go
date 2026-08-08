package orchestration

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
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

// DecodeAndValidateParentReport 是唯一公開的Report驗證seam。它嚴格解碼JSON、
// 驗證父層凍結的身份binding，並只回傳canonical repository-relative paths。
func DecodeAndValidateParentReport(data []byte, expected ExpectedParentReportBinding, repositoryRoot string, resolver Resolver) (ParentReport, error) {
	if err := validateRequiredParentReportFields(data); err != nil {
		return ParentReport{}, err
	}
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	var report ParentReport
	if err := decoder.Decode(&report); err != nil {
		return ParentReport{}, err
	}
	var extra any
	if err := decoder.Decode(&extra); err != io.EOF {
		return ParentReport{}, errors.New("Parent Report含trailing JSON value")
	}
	if err := validateParentReport(report, expected); err != nil {
		return ParentReport{}, err
	}

	handoffPath, err := canonicalRawPath(repositoryRoot, report.HandoffPath, resolver)
	if err != nil {
		return ParentReport{}, err
	}
	if handoffPath != expected.HandoffPath {
		return ParentReport{}, errors.New("handoff_path不符合ExpectedParentReportBinding")
	}

	paths := make(map[string]bool, len(report.ChangedPaths))
	canonicalPaths := make([]string, 0, len(report.ChangedPaths))
	for _, path := range report.ChangedPaths {
		canonical, pathErr := canonicalRawPath(repositoryRoot, path, resolver)
		if pathErr != nil {
			return ParentReport{}, pathErr
		}
		if paths[canonical] {
			return ParentReport{}, errors.New("changed_paths重複")
		}
		paths[canonical] = true
		canonicalPaths = append(canonicalPaths, canonical)
	}
	if !paths[handoffPath] {
		return ParentReport{}, errors.New("changed_paths必須包含handoff_path")
	}

	digests := make(map[string]bool, len(report.ChangedFilesSHA256))
	canonicalDigests := make([]ChangedFileSHA256, 0, len(report.ChangedFilesSHA256))
	for _, item := range report.ChangedFilesSHA256 {
		canonical, pathErr := canonicalRawPath(repositoryRoot, item.Path, resolver)
		if pathErr != nil {
			return ParentReport{}, pathErr
		}
		if canonical == handoffPath || !paths[canonical] || digests[canonical] {
			return ParentReport{}, errors.New("changed_files_sha256不符合非Handoff paths")
		}
		digests[canonical] = true
		canonicalDigests = append(canonicalDigests, ChangedFileSHA256{Path: canonical, SHA256: item.SHA256})
	}
	for path := range paths {
		if path != handoffPath && !digests[path] {
			return ParentReport{}, errors.New("非Handoff changed_path缺少雜湊")
		}
	}
	if len(digests) != len(paths)-1 {
		return ParentReport{}, errors.New("changed_files_sha256未與非Handoff paths一一對應")
	}
	report.HandoffPath = handoffPath
	report.ChangedPaths = canonicalPaths
	report.ChangedFilesSHA256 = canonicalDigests
	return report, nil
}

func validateRequiredParentReportFields(data []byte) error {
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(data, &fields); err != nil {
		return err
	}
	for _, field := range []string{"task_id", "status", "terminal_status", "child_thread_id", "fanout_batch_id", "changed_paths", "changed_files_sha256", "tests", "blockers", "handoff_path", "handoff_sha256", "commit_sha", "remote_sha", "next_step"} {
		value, exists := fields[field]
		if exists && isRequiredArrayField(field) && bytes.Equal(bytes.TrimSpace(value), []byte("null")) {
			return errors.New("Parent Report required array must not be null")
		}
		if !exists {
			return errors.New("Parent Report缺少必要欄位")
		}
	}
	return nil
}

func isRequiredArrayField(field string) bool {
	switch field {
	case "changed_paths", "changed_files_sha256", "tests", "blockers":
		return true
	default:
		return false
	}
}

func canonicalRawPath(repositoryRoot, rawPath string, resolver Resolver) (string, error) {
	canonical, err := CanonicalRepositoryPath(repositoryRoot, rawPath, resolver)
	if err != nil {
		return "", err
	}
	if rawPath != canonical {
		return "", errors.New("Report path必須已是canonical repository-relative path")
	}
	return canonical, nil
}

func validateParentReport(report ParentReport, expected ExpectedParentReportBinding) error {
	if blank(report.TaskID) || report.Status != "ready_for_parent_fan_in" || !isThreadID(report.ChildThreadID) || blank(report.FanoutBatchID) {
		return errors.New("Parent Report必要識別欄位無效")
	}
	if blank(expected.TaskID) || !isThreadID(expected.ChildThreadID) || blank(expected.FanoutBatchID) || !isTerminalStatus(expected.HandoffStatus) || blank(expected.HandoffPath) || !isLowerHex(expected.HandoffSHA256, 64) {
		return errors.New("ExpectedParentReportBinding無效")
	}
	if report.TaskID != expected.TaskID || report.ChildThreadID != expected.ChildThreadID || report.FanoutBatchID != expected.FanoutBatchID || report.TerminalStatus != expected.HandoffStatus || report.HandoffPath != expected.HandoffPath || report.HandoffSHA256 != expected.HandoffSHA256 {
		return errors.New("Parent Report不符合ExpectedParentReportBinding")
	}
	if !isTerminalStatus(report.TerminalStatus) || !isLowerHex(report.HandoffSHA256, 64) || !isLowerHex(report.CommitSHA, 40) || !isLowerHex(report.RemoteSHA, 40) || report.CommitSHA != report.RemoteSHA || blank(report.NextStep) {
		return errors.New("Parent Report終態或Git binding無效")
	}
	if len(report.ChangedPaths) == 0 {
		return errors.New("Parent Report必須包含changed_paths")
	}
	for _, changed := range report.ChangedFilesSHA256 {
		if blank(changed.Path) || !isLowerHex(changed.SHA256, 64) {
			return errors.New("changed_files_sha256格式無效")
		}
	}
	for _, test := range report.Tests {
		if blank(test.Command) || !isTestStatus(test.Status) || blank(test.Evidence) {
			return errors.New("tests項目格式無效")
		}
	}
	for _, blocker := range report.Blockers {
		if blank(blocker) {
			return errors.New("blockers含空值")
		}
	}
	if report.TerminalStatus == "complete" {
		if len(report.ChangedFilesSHA256) == 0 || len(report.Tests) == 0 || len(report.Blockers) != 0 {
			return errors.New("complete Parent Report必須有變更雜湊、至少一項passed test且無blocker")
		}
		for _, test := range report.Tests {
			if test.Status != "passed" {
				return errors.New("complete Parent Report所有tests必須passed")
			}
		}
		return nil
	}
	if len(report.Blockers) == 0 && !hasNonPassedTest(report.Tests) {
		return errors.New("非complete Parent Report必須有blocker或測試證據")
	}
	return nil
}

func hasNonPassedTest(tests []ParentReportTest) bool {
	for _, test := range tests {
		if test.Status == "failed" || test.Status == "not_run" {
			return true
		}
	}
	return false
}

func blank(value string) bool { return strings.TrimSpace(value) == "" }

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
