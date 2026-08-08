package policylease_test

import (
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
)

func TestDecodeAndValidateTradingLeaseForRequiredSessions(t *testing.T) {
	for _, session := range []policylease.Session{
		policylease.SessionDay,
		policylease.SessionNight,
		policylease.SessionCrossMidnight,
	} {
		lease := validLease(session)
		decoded, err := policylease.DecodeStrict([]byte(leaseJSON(lease)))
		if err != nil {
			t.Fatalf("DecodeStrict(%s): %v", session, err)
		}
		if err := policylease.Validate(decoded, mustTime("2026-08-09T08:00:00+08:00")); err != nil {
			t.Fatalf("Validate(%s): %v", session, err)
		}
	}
}

func TestValidateAcceptsNoTradeLease(t *testing.T) {
	lease := validLease(policylease.SessionDay)
	lease.NoTrade = true
	lease.StrategyAllocations = nil
	lease.RiskBudget.MaxContracts = 0
	if err := policylease.Validate(lease, mustTime("2026-08-09T08:00:00+08:00")); err != nil {
		t.Fatalf("Validate(no trade): %v", err)
	}
}

func TestValidateRejectsExpiredAndNotYetValidLease(t *testing.T) {
	lease := validLease(policylease.SessionDay)
	if err := policylease.Validate(lease, mustTime("2026-08-09T07:59:59+08:00")); err == nil {
		t.Fatal("Validate accepted a lease before issued_at")
	}
	if err := policylease.Validate(lease, mustTime("2026-08-09T09:00:00+08:00")); err == nil {
		t.Fatal("Validate accepted an expired lease")
	}
}

func TestDecodeStrictRejectsUnknownFieldAndTrailingJSON(t *testing.T) {
	base := leaseJSON(validLease(policylease.SessionDay))
	for _, input := range []string{
		strings.Replace(base, `"no_trade":false`, `"no_trade":false,"unexpected":true`, 1),
		base + ` {"another":true}`,
	} {
		if _, err := policylease.DecodeStrict([]byte(input)); err == nil {
			t.Fatalf("DecodeStrict accepted invalid JSON contract: %s", input)
		}
	}
}

func TestValidateRejectsDuplicateStrategyAndInvalidWeights(t *testing.T) {
	lease := validLease(policylease.SessionDay)
	lease.StrategyAllocations = append(lease.StrategyAllocations, lease.StrategyAllocations[0])
	if err := policylease.Validate(lease, mustTime("2026-08-09T08:00:00+08:00")); err == nil {
		t.Fatal("Validate accepted duplicate strategy")
	}

	lease = validLease(policylease.SessionDay)
	lease.StrategyAllocations[0].WeightBPS = -1
	if err := policylease.Validate(lease, mustTime("2026-08-09T08:00:00+08:00")); err == nil {
		t.Fatal("Validate accepted negative weight")
	}

	lease = validLease(policylease.SessionDay)
	lease.StrategyAllocations[0].WeightBPS = 9999
	if err := policylease.Validate(lease, mustTime("2026-08-09T08:00:00+08:00")); err == nil {
		t.Fatal("Validate accepted weights not totaling 10000 bps")
	}

	lease = validLease(policylease.SessionDay)
	lease.StrategyAllocations[0].WeightBPS = 10001
	if err := policylease.Validate(lease, mustTime("2026-08-09T08:00:00+08:00")); err == nil {
		t.Fatal("Validate accepted an individual weight above 10000 bps")
	}

	lease = validLease(policylease.SessionDay)
	lease.StrategyAllocations[0].WeightBPS = int(^uint(0) >> 1)
	if err := policylease.Validate(lease, mustTime("2026-08-09T08:00:00+08:00")); err == nil {
		t.Fatal("Validate accepted an extreme weight that could overflow total weight")
	}
}

func TestValidateRejectsRiskAndSessionFailures(t *testing.T) {
	lease := validLease(policylease.SessionDay)
	lease.RiskBudget.MaxContracts = 2
	if err := policylease.Validate(lease, mustTime("2026-08-09T08:00:00+08:00")); err == nil {
		t.Fatal("Validate accepted max_contracts outside scope")
	}

	lease = validLease(policylease.SessionDay)
	lease.RiskBudget.MaxContracts = -1
	if err := policylease.Validate(lease, mustTime("2026-08-09T08:00:00+08:00")); err == nil {
		t.Fatal("Validate accepted negative max_contracts")
	}

	lease = validLease(policylease.SessionDay)
	lease.Session = "unknown"
	if err := policylease.Validate(lease, mustTime("2026-08-09T08:00:00+08:00")); err == nil {
		t.Fatal("Validate accepted unknown session")
	}
}

func TestValidateRejectsNoTradeWithStrategyOrRiskBudget(t *testing.T) {
	lease := validLease(policylease.SessionDay)
	lease.NoTrade = true
	lease.RiskBudget.MaxContracts = 0
	if err := policylease.Validate(lease, mustTime("2026-08-09T08:00:00+08:00")); err == nil {
		t.Fatal("Validate accepted no-trade lease with strategy allocations")
	}

	lease = validLease(policylease.SessionDay)
	lease.NoTrade = true
	lease.StrategyAllocations = nil
	lease.RiskBudget.MaxContracts = 1
	if err := policylease.Validate(lease, mustTime("2026-08-09T08:00:00+08:00")); err == nil {
		t.Fatal("Validate accepted no-trade lease with non-zero max_contracts")
	}
}

func TestDecodeStrictRejectsMissingRequiredFields(t *testing.T) {
	base := leaseJSON(validLease(policylease.SessionDay))
	for _, field := range []string{`"schema_version":1,`, `"lease_id":"lease-1",`, `"issued_at":"2026-08-09T08:00:00+08:00",`, `"invalidation_conditions":[{"code":"manual_stop","description":"manual stop"}]`} {
		input := strings.Replace(base, field, "", 1)
		if _, err := policylease.DecodeStrict([]byte(input)); err == nil {
			t.Fatalf("DecodeStrict accepted missing required field %s", field)
		}
	}
}

func validLease(session policylease.Session) policylease.Lease {
	return policylease.Lease{
		SchemaVersion: 1,
		LeaseID:       "lease-1",
		LeaseVersion:  "1.0.0",
		IssuedAt:      mustTime("2026-08-09T08:00:00+08:00"),
		ExpiresAt:     mustTime("2026-08-09T08:30:00+08:00"),
		Session:       session,
		StrategyAllocations: []policylease.StrategyAllocation{{
			StrategyID: "strategy-1", StrategyVersion: "1.0.0", WeightBPS: 10000,
		}},
		RiskBudget: policylease.RiskBudget{MaxContracts: 1},
		NoTrade:    false,
		InvalidationConditions: []policylease.InvalidationCondition{{
			Code: "manual_stop", Description: "manual stop",
		}},
	}
}

func leaseJSON(lease policylease.Lease) string {
	return `{"schema_version":1,"lease_id":"` + lease.LeaseID + `","lease_version":"` + lease.LeaseVersion + `","issued_at":"` + lease.IssuedAt.Format(time.RFC3339) + `","expires_at":"` + lease.ExpiresAt.Format(time.RFC3339) + `","session":"` + string(lease.Session) + `","strategy_allocations":[{"strategy_id":"strategy-1","strategy_version":"1.0.0","weight_bps":10000}],"risk_budget":{"max_contracts":` + string(rune('0'+lease.RiskBudget.MaxContracts)) + `},"no_trade":false,"invalidation_conditions":[{"code":"manual_stop","description":"manual stop"}]}`
}

func mustTime(value string) time.Time {
	t, err := time.Parse(time.RFC3339, value)
	if err != nil {
		panic(err)
	}
	return t
}
