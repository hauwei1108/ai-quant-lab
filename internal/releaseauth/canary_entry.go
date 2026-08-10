// Package releaseauth 將獨立 Operational QA 的兩種放行決定收斂為不可自行建構、
// 且只適用於單一 Release／Plan／Bundle／Config 的 capability。
package releaseauth

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"
)

var ErrPreCanaryQASmokeDenied = errors.New("Phase 3c pre-canary QA smoke authorization denied")
var ErrCanaryEntryDenied = errors.New("Phase 3c canary-entry authorization denied")

type Binding struct {
	ReleaseID            string
	PlanSHA256           string
	BundleManifestSHA256 string
	ConfigSHA256         string
}

// PreCanaryQASmokeCapability 綁定 Release、Frozen QA Plan、已完成 staging 的
// bundle 與 config。它不能當作 CanaryCapability 使用。
type PreCanaryQASmokeCapability struct {
	binding        Binding
	document       []byte
	documentSHA256 string
}

func (c PreCanaryQASmokeCapability) Allows(binding Binding) bool {
	return validBinding(c.binding) && c.binding == binding
}
func (c PreCanaryQASmokeCapability) Document() []byte       { return append([]byte(nil), c.document...) }
func (c PreCanaryQASmokeCapability) DocumentSHA256() string { return c.documentSHA256 }

// CanaryCapability 額外精確綁定 bundle 與 config hash，才可允許正式 scheduler。
type CanaryCapability struct{ binding Binding }

func (c CanaryCapability) Allows(binding Binding) bool {
	return validBinding(c.binding) && c.binding == binding
}

type rawDecision struct {
	SchemaVersion          *int     `json:"operational_qa_decision_artifact_schema_version"`
	Target                 *string  `json:"target"`
	ReleaseID              *string  `json:"release_id"`
	Result                 *string  `json:"result"`
	CanEnterCanary         *bool    `json:"can_enter_canary"`
	OfflinePreflight       *string  `json:"offline_release_preflight"`
	ZeroTransactionOnly    *bool    `json:"zero_transaction_only"`
	ReleaseCanaryState     *string  `json:"release_canary_state"`
	Plan                   *rawPlan `json:"plan"`
	BundleManifestSHA256   *string  `json:"bundle_manifest_sha256"`
	ConfigSHA256           *string  `json:"config_sha256"`
	CapitalEffect          *string  `json:"capital_effect"`
	ExecutionAuthorization *bool    `json:"execution_authorization"`
	InvestmentDecision     *bool    `json:"investment_decision"`
	LiveEffect             *string  `json:"live_effect"`
	PaperExpansion         *bool    `json:"paper_expansion_permitted"`
	RiskApproval           *bool    `json:"risk_approval"`
	BrokerAuthorityChanged *bool    `json:"broker_authority_changed"`
}
type rawPlan struct {
	SHA256 *string `json:"sha256"`
}

func LoadPreCanaryQASmoke(path string, want Binding) (PreCanaryQASmokeCapability, error) {
	raw, document, err := load(path, want, "pre_canary_qa_smoke", true, ErrPreCanaryQASmokeDenied)
	if err != nil {
		return PreCanaryQASmokeCapability{}, err
	}
	if *raw.OfflinePreflight != "passed" || !*raw.ZeroTransactionOnly || *raw.CanEnterCanary || *raw.ReleaseCanaryState != "frozen" {
		return PreCanaryQASmokeCapability{}, ErrPreCanaryQASmokeDenied
	}
	sum := sha256.Sum256(document)
	return PreCanaryQASmokeCapability{binding: binding(raw), document: append([]byte(nil), document...), documentSHA256: hex.EncodeToString(sum[:])}, nil
}

func LoadCanaryEntry(path string, want Binding) (CanaryCapability, error) {
	raw, _, err := load(path, want, "canary_entry", true, ErrCanaryEntryDenied)
	if err != nil {
		return CanaryCapability{}, err
	}
	if !*raw.CanEnterCanary || *raw.ReleaseCanaryState != "canary" {
		return CanaryCapability{}, ErrCanaryEntryDenied
	}
	return CanaryCapability{binding: binding(raw)}, nil
}

func load(path string, want Binding, target string, requireBundle bool, denied error) (rawDecision, []byte, error) {
	if !validBaseBinding(want) || requireBundle && !validBinding(want) {
		return rawDecision{}, nil, fmt.Errorf("%w: expected binding is invalid", denied)
	}
	document, err := os.ReadFile(path)
	if err != nil {
		return rawDecision{}, nil, fmt.Errorf("%w: read decision: %v", denied, err)
	}
	var raw rawDecision
	decoder := json.NewDecoder(bytes.NewReader(document))
	decoder.DisallowUnknownFields()
	if err = decoder.Decode(&raw); err != nil {
		return rawDecision{}, nil, fmt.Errorf("%w: invalid decision JSON: %v", denied, err)
	}
	var trailing any
	if err = decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return rawDecision{}, nil, fmt.Errorf("%w: decision JSON has trailing content", denied)
	}
	if !approved(raw, target, requireBundle) || *raw.ReleaseID != want.ReleaseID || *raw.Plan.SHA256 != want.PlanSHA256 {
		return rawDecision{}, nil, denied
	}
	if requireBundle && binding(raw) != want {
		return rawDecision{}, nil, denied
	}
	return raw, document, nil
}

func approved(raw rawDecision, target string, requireBundle bool) bool {
	if raw.SchemaVersion == nil || raw.Target == nil || raw.ReleaseID == nil || raw.Result == nil || raw.CanEnterCanary == nil || raw.OfflinePreflight == nil || raw.ZeroTransactionOnly == nil || raw.ReleaseCanaryState == nil || raw.Plan == nil || raw.Plan.SHA256 == nil || raw.CapitalEffect == nil || raw.ExecutionAuthorization == nil || raw.InvestmentDecision == nil || raw.LiveEffect == nil || raw.PaperExpansion == nil || raw.RiskApproval == nil || raw.BrokerAuthorityChanged == nil {
		return false
	}
	if *raw.SchemaVersion != 1 || *raw.Target != target || *raw.Result != "passed" || *raw.CapitalEffect != "none" || *raw.ExecutionAuthorization || *raw.InvestmentDecision || *raw.LiveEffect != "none" || *raw.PaperExpansion || *raw.RiskApproval || *raw.BrokerAuthorityChanged || !validBaseBinding(Binding{ReleaseID: *raw.ReleaseID, PlanSHA256: *raw.Plan.SHA256}) {
		return false
	}
	return !requireBundle || raw.BundleManifestSHA256 != nil && raw.ConfigSHA256 != nil && validBinding(binding(raw))
}
func binding(raw rawDecision) Binding {
	return Binding{ReleaseID: *raw.ReleaseID, PlanSHA256: *raw.Plan.SHA256, BundleManifestSHA256: *raw.BundleManifestSHA256, ConfigSHA256: *raw.ConfigSHA256}
}
func validBinding(value Binding) bool {
	return validBaseBinding(value) && validSHA(value.BundleManifestSHA256) && validSHA(value.ConfigSHA256)
}
func validBaseBinding(value Binding) bool {
	return required(value.ReleaseID) && validSHA(value.PlanSHA256)
}
func required(value string) bool {
	return value != "" && strings.TrimSpace(value) == value && !strings.ContainsRune(value, '\x00')
}
func validSHA(value string) bool {
	if len(value) != 64 {
		return false
	}
	for _, r := range value {
		if !(r >= '0' && r <= '9' || r >= 'a' && r <= 'f') {
			return false
		}
	}
	return true
}
