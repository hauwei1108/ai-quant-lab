// Package policylease validates the small, versioned contract issued by an
// Investment Agent for one deterministic runtime session.
package policylease

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"strings"
	"time"
)

const SchemaVersion = 1

type Session string

const (
	SessionDay           Session = "day"
	SessionNight         Session = "night"
	SessionCrossMidnight Session = "cross_midnight"
)

type Lease struct {
	SchemaVersion          int                     `json:"schema_version"`
	LeaseID                string                  `json:"lease_id"`
	LeaseVersion           string                  `json:"lease_version"`
	IssuedAt               time.Time               `json:"issued_at"`
	ExpiresAt              time.Time               `json:"expires_at"`
	Session                Session                 `json:"session"`
	StrategyAllocations    []StrategyAllocation    `json:"strategy_allocations"`
	RiskBudget             RiskBudget              `json:"risk_budget"`
	NoTrade                bool                    `json:"no_trade"`
	InvalidationConditions []InvalidationCondition `json:"invalidation_conditions"`
}

type StrategyAllocation struct {
	StrategyID      string `json:"strategy_id"`
	StrategyVersion string `json:"strategy_version"`
	WeightBPS       int    `json:"weight_bps"`
}

type RiskBudget struct {
	MaxContracts int `json:"max_contracts"`
}

type InvalidationCondition struct {
	Code        string `json:"code"`
	Description string `json:"description"`
}

var (
	errInvalidJSON          = errors.New("invalid policy lease JSON")
	errMissingRequiredField = errors.New("policy lease missing required field")
	errInvalidLease         = errors.New("invalid policy lease")
)

// DecodeStrict decodes exactly one JSON lease object. Unknown fields, missing
// required fields, and trailing JSON values are rejected without echoing input.
func DecodeStrict(data []byte) (Lease, error) {
	var raw rawLease
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&raw); err != nil {
		return Lease{}, errInvalidJSON
	}
	var trailing any
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return Lease{}, errInvalidJSON
	}
	if raw.SchemaVersion == nil || raw.LeaseID == nil || raw.LeaseVersion == nil ||
		raw.IssuedAt == nil || raw.ExpiresAt == nil || raw.Session == nil ||
		raw.StrategyAllocations == nil || raw.RiskBudget == nil || raw.NoTrade == nil ||
		raw.InvalidationConditions == nil {
		return Lease{}, errMissingRequiredField
	}
	return Lease{
		SchemaVersion:          *raw.SchemaVersion,
		LeaseID:                *raw.LeaseID,
		LeaseVersion:           *raw.LeaseVersion,
		IssuedAt:               *raw.IssuedAt,
		ExpiresAt:              *raw.ExpiresAt,
		Session:                *raw.Session,
		StrategyAllocations:    *raw.StrategyAllocations,
		RiskBudget:             *raw.RiskBudget,
		NoTrade:                *raw.NoTrade,
		InvalidationConditions: *raw.InvalidationConditions,
	}, nil
}

// Validate checks the lease at an explicit instant. It never consults a
// clock, market source, strategy file, risk tool, or broker.
func Validate(lease Lease, at time.Time) error {
	if lease.SchemaVersion != SchemaVersion || strings.TrimSpace(lease.LeaseID) == "" || strings.TrimSpace(lease.LeaseVersion) == "" {
		return errInvalidLease
	}
	if lease.IssuedAt.IsZero() || lease.ExpiresAt.IsZero() || !lease.ExpiresAt.After(lease.IssuedAt) {
		return errInvalidLease
	}
	if at.Before(lease.IssuedAt) || !at.Before(lease.ExpiresAt) {
		return errInvalidLease
	}
	if !validSession(lease.Session) || len(lease.InvalidationConditions) == 0 {
		return errInvalidLease
	}
	for _, condition := range lease.InvalidationConditions {
		if strings.TrimSpace(condition.Code) == "" || strings.TrimSpace(condition.Description) == "" {
			return errInvalidLease
		}
	}
	if lease.RiskBudget.MaxContracts < 0 || lease.RiskBudget.MaxContracts > 1 {
		return errInvalidLease
	}
	if lease.NoTrade {
		if len(lease.StrategyAllocations) != 0 || lease.RiskBudget.MaxContracts != 0 {
			return errInvalidLease
		}
		return nil
	}
	if len(lease.StrategyAllocations) == 0 {
		return errInvalidLease
	}
	seen := make(map[string]struct{}, len(lease.StrategyAllocations))
	totalWeight := 0
	for _, allocation := range lease.StrategyAllocations {
		if strings.TrimSpace(allocation.StrategyID) == "" || strings.TrimSpace(allocation.StrategyVersion) == "" || allocation.WeightBPS <= 0 || allocation.WeightBPS > 10000 {
			return errInvalidLease
		}
		if totalWeight > 10000-allocation.WeightBPS {
			return errInvalidLease
		}
		key := allocation.StrategyID + "\x00" + allocation.StrategyVersion
		if _, exists := seen[key]; exists {
			return errInvalidLease
		}
		seen[key] = struct{}{}
		totalWeight += allocation.WeightBPS
	}
	if totalWeight != 10000 {
		return errInvalidLease
	}
	return nil
}

func validSession(session Session) bool {
	return session == SessionDay || session == SessionNight || session == SessionCrossMidnight
}

type rawLease struct {
	SchemaVersion          *int                     `json:"schema_version"`
	LeaseID                *string                  `json:"lease_id"`
	LeaseVersion           *string                  `json:"lease_version"`
	IssuedAt               *time.Time               `json:"issued_at"`
	ExpiresAt              *time.Time               `json:"expires_at"`
	Session                *Session                 `json:"session"`
	StrategyAllocations    *[]StrategyAllocation    `json:"strategy_allocations"`
	RiskBudget             *RiskBudget              `json:"risk_budget"`
	NoTrade                *bool                    `json:"no_trade"`
	InvalidationConditions *[]InvalidationCondition `json:"invalidation_conditions"`
}
