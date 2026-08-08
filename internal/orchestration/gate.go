package orchestration

import "strings"

// FanOutPreflight 是建立子任務前可由程式重跑的最小輸入。
type FanOutPreflight struct {
	RepositoryRoot              string
	DependenciesSatisfied       bool
	WriteSets                   [][]string
	SharedContractRefs          [][]string
	SharedRegistryRefs          [][]string
	SharedTemplateRefs          [][]string
	ParentReportTransport       string
	TerminalParentReportPresent bool
}

// FanOutPreflightResult 是fail-closed預檢結果；Allowed為false時不得fan-out。
type FanOutPreflightResult struct {
	Allowed bool
	Reasons []string
}

// EvaluateFanOutPreflight 驗證依賴、write set、共享資源與Parent Report條件。
// 所有未知路徑與不完整輸入都會回傳Allowed=false。
func EvaluateFanOutPreflight(input FanOutPreflight, resolver Resolver) FanOutPreflightResult {
	reasons := make([]string, 0)
	if !input.DependenciesSatisfied {
		reasons = append(reasons, "dependencies_unsatisfied")
	}
	if !validParentReportTransport(input.ParentReportTransport) {
		reasons = append(reasons, "parent_report_transport_unavailable")
	}
	if !input.TerminalParentReportPresent {
		reasons = append(reasons, "missing_terminal_parent_report")
	}
	if len(input.WriteSets) == 0 {
		reasons = append(reasons, "missing_write_set")
	}
	for _, writeSet := range input.WriteSets {
		if len(writeSet) == 0 {
			reasons = append(reasons, "missing_write_set")
			break
		}
	}
	for left := 0; left < len(input.WriteSets); left++ {
		for right := left + 1; right < len(input.WriteSets); right++ {
			conflict, err := DetectWriteSetConflicts(input.RepositoryRoot, input.WriteSets[left], input.WriteSets[right], resolver)
			if err != nil {
				reasons = append(reasons, "canonical_write_set_unknown")
				continue
			}
			if conflict {
				reasons = append(reasons, "canonical_write_set_conflict")
			}
		}
	}
	if hasSharedReference(input.SharedContractRefs) || hasSharedReference(input.SharedRegistryRefs) || hasSharedReference(input.SharedTemplateRefs) {
		reasons = append(reasons, "shared_contract_registry_template")
	}
	return FanOutPreflightResult{Allowed: len(reasons) == 0, Reasons: reasons}
}

func validParentReportTransport(value string) bool {
	switch value {
	case "native_subagent_return", "standalone_message", "parent_polling_acknowledgement":
		return true
	default:
		return false
	}
}

func hasSharedReference(referenceSets [][]string) bool {
	seen := make(map[string]struct{})
	for _, references := range referenceSets {
		for _, reference := range references {
			canonical := strings.ToLower(strings.ReplaceAll(strings.TrimSpace(reference), `\`, "/"))
			if canonical == "" {
				return true
			}
			if _, exists := seen[canonical]; exists {
				return true
			}
			seen[canonical] = struct{}{}
		}
	}
	return false
}
