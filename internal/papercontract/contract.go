// Package papercontract owns validation that must be identical at every local
// Paper trust boundary.  It contains no market, Risk, Broker, or Agent
// selection logic.
package papercontract

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"
)

const (
	DecisionCash   = "cash"
	DecisionOrders = "orders"
)

var ErrInvalid = errors.New("paper contract invalid")

// Decision is deliberately independent from runtime.PortfolioDecision so the
// same domain rule can be used by selection, Runtime, and CLI decoders without
// creating an import cycle.
type Decision struct {
	Decision        string
	StrategyID      string
	StrategyVersion string
	Rationale       string
}

type Identity struct {
	StrategyID      string
	StrategyVersion string
}

type LeaseState struct {
	NoTrade          bool
	MaxContracts     int
	Allocations      []Identity
	AllocationWeight []int
}

type Evidence struct {
	Type   string `json:"type"`
	Path   string `json:"path"`
	SHA256 string `json:"sha256"`
}

// TaskContext is the minimal explicit operational context required by the
// daily Paper seam.  It intentionally accepts the existing context vocabulary
// rather than creating a second permission model.
type TaskContext struct {
	SchemaVersion         int      `json:"context_schema_version"`
	ContextID             string   `json:"context_id"`
	Version               string   `json:"version"`
	TaskID                string   `json:"task_id"`
	Mode                  string   `json:"mode"`
	Status                string   `json:"status"`
	Product               string   `json:"product,omitempty"`
	Products              []string `json:"products,omitempty"`
	AsOf                  string   `json:"as_of,omitempty"`
	ExecutionSession      string   `json:"execution_session,omitempty"`
	MaximumTotalContracts int      `json:"maximum_total_contracts,omitempty"`
}

type MarketRegime struct {
	SchemaVersion int        `json:"schema_version"`
	RegimeID      string     `json:"regime_id"`
	AsOf          string     `json:"as_of"`
	Product       string     `json:"product"`
	Session       string     `json:"session"`
	Direction     string     `json:"direction"`
	Volatility    string     `json:"volatility"`
	Confidence    float64    `json:"confidence"`
	FinalDecider  string     `json:"final_decider"`
	Evidence      []Evidence `json:"evidence,omitempty"`
}

type Contract struct {
	Product   string `json:"product"`
	Session   string `json:"session"`
	Frequency string `json:"frequency"`
}

func ValidateDecision(decision Decision, lease LeaseState, signals []Identity, require bool) error {
	if !require {
		return nil
	}
	if strings.TrimSpace(decision.Rationale) == "" || strings.TrimSpace(decision.Rationale) != decision.Rationale {
		return fmt.Errorf("%w: rationale", ErrInvalid)
	}
	switch decision.Decision {
	case DecisionCash:
		if decision.StrategyID != "" || decision.StrategyVersion != "" || !lease.NoTrade || lease.MaxContracts != 0 || len(lease.Allocations) != 0 || len(signals) != 0 {
			return fmt.Errorf("%w: cash does not match no-trade lease", ErrInvalid)
		}
	case DecisionOrders:
		if lease.NoTrade || lease.MaxContracts != 1 || len(lease.Allocations) != 1 || len(signals) != 1 || len(lease.AllocationWeight) != 1 || lease.AllocationWeight[0] != 10000 {
			return fmt.Errorf("%w: orders must contain one full-weight allocation", ErrInvalid)
		}
		allocation, signal := lease.Allocations[0], signals[0]
		if decision.StrategyID == "" || decision.StrategyVersion == "" || allocation != signal || allocation.StrategyID != decision.StrategyID || allocation.StrategyVersion != decision.StrategyVersion {
			return fmt.Errorf("%w: selected identity drift", ErrInvalid)
		}
	default:
		return fmt.Errorf("%w: decision must be cash or orders", ErrInvalid)
	}
	return nil
}

func ValidateTaskContext(context TaskContext, product, session, asOf string) error {
	if context.SchemaVersion < 1 || strings.TrimSpace(context.ContextID) == "" || strings.TrimSpace(context.Version) == "" || strings.TrimSpace(context.TaskID) == "" || context.Mode != "paper" || context.Status != "active" {
		return fmt.Errorf("%w: active paper Task Context required", ErrInvalid)
	}
	if product == "" || !contextHasProduct(context, product) || context.ExecutionSession != "" && context.ExecutionSession != session {
		return fmt.Errorf("%w: Task Context product/session mismatch", ErrInvalid)
	}
	if context.AsOf != "" && context.AsOf != asOf {
		return fmt.Errorf("%w: Task Context as-of mismatch", ErrInvalid)
	}
	if context.MaximumTotalContracts != 1 {
		return fmt.Errorf("%w: Paper maximum contracts must be one", ErrInvalid)
	}
	return nil
}

func ValidateRegime(regime MarketRegime, product, session, asOf string) error {
	if strings.TrimSpace(regime.RegimeID) == "" || regime.AsOf != asOf || regime.Product != product || regime.Session != session || regime.FinalDecider == "" || regime.Direction == "" || regime.Volatility == "" || regime.Confidence < 0 || regime.Confidence > 1 || len(regime.Evidence) == 0 || !validDirection(regime.Direction) || !validVolatility(regime.Volatility) {
		return fmt.Errorf("%w: Market Regime missing or mismatched", ErrInvalid)
	}
	for _, item := range regime.Evidence {
		if !validEvidence(item) {
			return fmt.Errorf("%w: Market Regime evidence invalid", ErrInvalid)
		}
	}
	return nil
}

func ValidateContract(contract Contract, product, session string) error {
	if contract.Product != product || contract.Session != session || contract.Frequency != "daily" {
		return fmt.Errorf("%w: contract mismatch", ErrInvalid)
	}
	return nil
}

func ValidateEvidence(evidence []Evidence) error {
	if len(evidence) == 0 {
		return fmt.Errorf("%w: evidence missing", ErrInvalid)
	}
	for _, item := range evidence {
		if !validEvidence(item) {
			return fmt.Errorf("%w: evidence invalid", ErrInvalid)
		}
	}
	return nil
}

func Digest(value any) (string, error) {
	encoded, err := canonicalJSON(value)
	if err != nil {
		return "", err
	}
	digest := sha256.Sum256(encoded)
	return hex.EncodeToString(digest[:]), nil
}

func DateAt(at time.Time) (string, error) {
	if at.IsZero() {
		return "", fmt.Errorf("%w: time is zero", ErrInvalid)
	}
	return at.In(time.FixedZone("Asia/Taipei", 8*60*60)).Format("2006-01-02"), nil
}

func contextHasProduct(value TaskContext, product string) bool {
	if value.Product == product {
		return true
	}
	for _, item := range value.Products {
		if strings.EqualFold(item, product) {
			return true
		}
	}
	return false
}

func validEvidence(item Evidence) bool {
	if strings.TrimSpace(item.Type) == "" || strings.TrimSpace(item.Path) == "" || len(item.SHA256) != 64 {
		return false
	}
	for _, char := range item.SHA256 {
		if !(char >= '0' && char <= '9' || char >= 'a' && char <= 'f') {
			return false
		}
	}
	return true
}

func validDirection(value string) bool {
	return value == "Bull" || value == "Bear" || value == "Sideway" || value == "uncertain"
}
func validVolatility(value string) bool {
	return value == "Low" || value == "Normal" || value == "High" || value == "uncertain"
}

func canonicalJSON(value any) ([]byte, error) {
	// encoding/json emits deterministic object-key order for maps and preserves
	// struct field order.  All callers pass typed contract structs here.
	return json.Marshal(value)
}
