// Package paperrisk defines immutable, fail-closed local Paper risk decisions.
package paperrisk

import (
	"context"
	"strings"
)

const (
	ReasonContextMissing          = "context_missing"
	ReasonPolicyMissing           = "policy_missing"
	ReasonSnapshotMissing         = "snapshot_missing"
	ReasonAutomationGateMissing   = "automation_gate_missing"
	ReasonSessionEvidenceMissing  = "session_evidence_missing"
	ReasonDecisionEvidenceMissing = "decision_evidence_missing"
	ReasonRejected                = "risk_rejected"
)

// EvidenceIdentity 是不可變 risk decision evidence 的身分。
type EvidenceIdentity struct {
	kind   string
	path   string
	sha256 string
}

// NewEvidenceIdentity 建立具可驗證 SHA-256 的 evidence identity。
func NewEvidenceIdentity(kind, path, sha256 string) (EvidenceIdentity, error) {
	if !required(kind) || !required(path) || !sha256Hex(sha256) {
		return EvidenceIdentity{}, ErrInvalidEvidenceIdentity
	}
	return EvidenceIdentity{kind: kind, path: path, sha256: sha256}, nil
}

func (e EvidenceIdentity) Kind() string   { return e.kind }
func (e EvidenceIdentity) Path() string   { return e.path }
func (e EvidenceIdentity) SHA256() string { return e.sha256 }
func (e EvidenceIdentity) Present() bool  { return e.kind != "" && e.path != "" && e.sha256 != "" }

// Request 是 Risk Decision 的所有必要前提；缺任一前提一律回傳拒絕。
type Request struct {
	Context          string
	Policy           string
	Snapshot         string
	AutomationGate   string
	SessionEvidence  string
	DecisionEvidence EvidenceIdentity
	Approved         bool
	ReasonCode       string
}

// Decision 的欄位私有化，避免呼叫端取得批准後再覆寫為另一種結果或 Evidence。
type Decision struct {
	allowed    bool
	reasonCode string
	evidence   EvidenceIdentity
	riskState  RiskState
}

func (d Decision) Allowed() bool              { return d.allowed }
func (d Decision) ReasonCode() string         { return d.reasonCode }
func (d Decision) Evidence() EvidenceIdentity { return d.evidence }
func (d Decision) RiskState() RiskState       { return d.riskState }

// Evaluate 不執行外部 Risk Tool；它只把完整、已判定的前提封裝為不可覆寫的決定。
// 正式 adapter 未加入前，缺少任何治理前提必定 fail closed。
func Evaluate(ctx context.Context, request Request) (Decision, error) {
	if err := ctx.Err(); err != nil {
		return Decision{reasonCode: ReasonRejected}, err
	}
	if !required(request.Context) {
		return rejected(ReasonContextMissing), nil
	}
	if !required(request.Policy) {
		return rejected(ReasonPolicyMissing), nil
	}
	if !required(request.Snapshot) {
		return rejected(ReasonSnapshotMissing), nil
	}
	if !required(request.AutomationGate) {
		return rejected(ReasonAutomationGateMissing), nil
	}
	if !required(request.SessionEvidence) {
		return rejected(ReasonSessionEvidenceMissing), nil
	}
	if !request.DecisionEvidence.Present() {
		return rejected(ReasonDecisionEvidenceMissing), nil
	}
	if !request.Approved {
		return Decision{reasonCode: nonEmptyReason(request.ReasonCode), evidence: request.DecisionEvidence}, nil
	}
	return Decision{allowed: true, reasonCode: nonEmptyReason(request.ReasonCode), evidence: request.DecisionEvidence}, nil
}

func rejected(reason string) Decision { return Decision{reasonCode: reason} }

func nonEmptyReason(value string) string {
	if required(value) {
		return value
	}
	return ReasonRejected
}

func required(value string) bool {
	return strings.TrimSpace(value) != "" && strings.TrimSpace(value) == value
}

func sha256Hex(value string) bool {
	if len(value) != 64 {
		return false
	}
	for _, character := range value {
		if !((character >= '0' && character <= '9') || (character >= 'a' && character <= 'f')) {
			return false
		}
	}
	return true
}
