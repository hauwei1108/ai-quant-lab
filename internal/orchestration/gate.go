package orchestration

// FanOutPreflight 是建立子任務前可由程式重跑的最小輸入。
type FanOutPreflight struct {
	RepositoryRoot        string
	DependenciesSatisfied bool
	WriteSets             [][]string
	SharedContractRefs    [][]string
	SharedRegistryRefs    [][]string
	SharedTemplateRefs    [][]string
	ParentReportTransport string
	MaxParallelChildren   int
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
	if input.MaxParallelChildren <= 0 || len(input.WriteSets) > input.MaxParallelChildren {
		reasons = append(reasons, "max_parallel_children_blocked")
	}
	if len(input.WriteSets) == 0 {
		reasons = append(reasons, "missing_write_set")
	}
	for _, writeSet := range input.WriteSets {
		if len(writeSet) == 0 {
			reasons = append(reasons, "missing_write_set")
			break
		}
		for _, path := range writeSet {
			if _, err := CanonicalRepositoryPath(input.RepositoryRoot, path, resolver); err != nil {
				reasons = append(reasons, "canonical_write_set_unknown")
				break
			}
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
	if sharedReferencesConflict(input, resolver) {
		reasons = append(reasons, "shared_contract_registry_template")
	}
	return FanOutPreflightResult{Allowed: len(reasons) == 0, Reasons: reasons}
}

// FanInVerification 是父Thread在子任務終態後使用的聚合輸入。
type FanInVerification struct {
	RepositoryRoot     string
	ExpectedChildCount int
	HandoffStatuses    []string
	ParentReports      [][]byte
}
type FanInVerificationResult struct {
	Allowed bool
	Reasons []string
}

// EvaluateFanInVerification 只在fan-in檢查終態Handoff與Report數量及binding。
func EvaluateFanInVerification(input FanInVerification, resolver Resolver) FanInVerificationResult {
	if input.ExpectedChildCount <= 0 || len(input.HandoffStatuses) != input.ExpectedChildCount || len(input.ParentReports) != input.ExpectedChildCount {
		return FanInVerificationResult{Reasons: []string{"terminal_evidence_count_mismatch"}}
	}
	for i, status := range input.HandoffStatuses {
		if !isTerminalStatus(status) {
			return FanInVerificationResult{Reasons: []string{"invalid_handoff_status"}}
		}
		if _, err := DecodeAndValidateParentReport(input.ParentReports[i], status, input.RepositoryRoot, resolver); err != nil {
			return FanInVerificationResult{Reasons: []string{"parent_report_invalid"}}
		}
	}
	return FanInVerificationResult{Allowed: true}
}

func validParentReportTransport(value string) bool {
	switch value {
	case "native_subagent_return", "standalone_message", "parent_polling_acknowledgement":
		return true
	default:
		return false
	}
}

func sharedReferencesConflict(input FanOutPreflight, resolver Resolver) bool {
	for _, group := range [][][]string{input.SharedContractRefs, input.SharedRegistryRefs, input.SharedTemplateRefs} {
		if len(group) > len(input.WriteSets) {
			return true
		}
	}
	sets := make([][]string, len(input.WriteSets))
	for i := range sets {
		for _, group := range [][][]string{input.SharedContractRefs, input.SharedRegistryRefs, input.SharedTemplateRefs} {
			if i < len(group) {
				sets[i] = append(sets[i], group[i]...)
			}
		}
	}
	seen := make(map[string]int)
	for owner, references := range sets {
		for _, reference := range references {
			canonical, err := CanonicalRepositoryPath(input.RepositoryRoot, reference, resolver)
			if err != nil || canonical == "" {
				return true
			}
			if previousOwner, exists := seen[canonical]; exists && previousOwner != owner {
				return true
			}
			seen[canonical] = owner
		}
	}
	return false
}
