// Package paperrisk defines immutable, fail-closed local Paper risk decisions.
package paperrisk

import (
	"strings"
)

const (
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

// Decision 的欄位私有化，避免呼叫端取得批准後再覆寫為另一種結果或 Evidence。
// 唯一能產生 allowed 決定的是本套件內的固定政策評估（EvaluateTMFPolicy13、
// EvaluateTMFPortfolio）；沒有任何只憑呼叫端布林就放行的入口。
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

func rejected(reason string) Decision { return Decision{reasonCode: reason} }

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
