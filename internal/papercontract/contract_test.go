package papercontract

import (
	"errors"
	"strings"
	"testing"
	"time"
)

var (
	fullWeight = []int{10000}
	identity   = Identity{StrategyID: "tmf-foreign-options-agreement-only", StrategyVersion: "0.1.0"}
	evidence   = Evidence{Type: "market_regime", Path: "workspace/market-regimes/2026-10-21.json", SHA256: strings.Repeat("a", 64)}
)

func TestValidateDecisionRequiresTheLeaseAndSignalsToAgree(t *testing.T) {
	orders := Decision{Decision: DecisionOrders, StrategyID: identity.StrategyID, StrategyVersion: identity.StrategyVersion, Rationale: "selected"}
	cash := Decision{Decision: DecisionCash, Rationale: "no eligible strategy"}
	ordersLease := LeaseState{MaxContracts: 1, Allocations: []Identity{identity}, AllocationWeight: fullWeight}
	cashLease := LeaseState{NoTrade: true}
	other := Identity{StrategyID: identity.StrategyID, StrategyVersion: "0.2.0"}
	cases := []struct {
		name     string
		decision Decision
		lease    LeaseState
		signals  []Identity
		require  bool
		valid    bool
	}{
		{"orders with one full-weight allocation", orders, ordersLease, []Identity{identity}, true, true},
		{"cash with a no-trade lease", cash, cashLease, nil, true, true},
		{"not required skips every check", Decision{Decision: "whatever"}, LeaseState{}, nil, false, true},
		{"empty rationale", Decision{Decision: DecisionOrders, StrategyID: identity.StrategyID, StrategyVersion: identity.StrategyVersion}, ordersLease, []Identity{identity}, true, false},
		{"padded rationale", Decision{Decision: DecisionCash, Rationale: " padded "}, cashLease, nil, true, false},
		{"unknown decision", Decision{Decision: "hold", Rationale: "x"}, cashLease, nil, true, false},
		{"cash with an allocation", cash, LeaseState{NoTrade: true, Allocations: []Identity{identity}}, nil, true, false},
		{"cash with a signal", cash, cashLease, []Identity{identity}, true, false},
		{"cash naming a strategy", Decision{Decision: DecisionCash, StrategyID: identity.StrategyID, Rationale: "x"}, cashLease, nil, true, false},
		{"orders on a no-trade lease", orders, LeaseState{NoTrade: true, MaxContracts: 1, Allocations: []Identity{identity}, AllocationWeight: fullWeight}, []Identity{identity}, true, false},
		{"orders with two contracts", orders, LeaseState{MaxContracts: 2, Allocations: []Identity{identity}, AllocationWeight: fullWeight}, []Identity{identity}, true, false},
		{"orders with partial weight", orders, LeaseState{MaxContracts: 1, Allocations: []Identity{identity}, AllocationWeight: []int{5000}}, []Identity{identity}, true, false},
		{"orders without a signal", orders, ordersLease, nil, true, false},
		{"orders with two signals", orders, ordersLease, []Identity{identity, identity}, true, false},
		{"signal drifted from the allocation", orders, ordersLease, []Identity{other}, true, false},
		{"decision drifted from the allocation", Decision{Decision: DecisionOrders, StrategyID: other.StrategyID, StrategyVersion: other.StrategyVersion, Rationale: "x"}, ordersLease, []Identity{identity}, true, false},
		{"orders without a version", Decision{Decision: DecisionOrders, StrategyID: identity.StrategyID, Rationale: "x"}, ordersLease, []Identity{identity}, true, false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			err := ValidateDecision(tc.decision, tc.lease, tc.signals, tc.require)
			if (err == nil) != tc.valid || err != nil && !errors.Is(err, ErrInvalid) {
				t.Fatalf("valid=%v err=%v", tc.valid, err)
			}
		})
	}
}

func TestValidateTaskContextRequiresAnActivePaperContextForTheProductAndDay(t *testing.T) {
	base := TaskContext{SchemaVersion: 1, ContextID: "tmf-multi-day-paper", Version: "1.0.0", TaskID: "tmf-paper-day", Mode: "paper", Status: "active", Product: "TMF", AsOf: "2026-10-21", ExecutionSession: "day", MaximumTotalContracts: 1}
	mutate := func(change func(*TaskContext)) TaskContext {
		value := base
		value.Products = append([]string{}, base.Products...)
		change(&value)
		return value
	}
	cases := []struct {
		name    string
		context TaskContext
		product string
		session string
		asOf    string
		valid   bool
	}{
		{"exact match", base, "TMF", "day", "2026-10-21", true},
		{"product listed in products", mutate(func(c *TaskContext) { c.Product = ""; c.Products = []string{"tx", "tmf"} }), "TMF", "day", "2026-10-21", true},
		{"no session or as-of pin", mutate(func(c *TaskContext) { c.ExecutionSession = ""; c.AsOf = "" }), "TMF", "night", "2026-12-31", true},
		{"schema zero", mutate(func(c *TaskContext) { c.SchemaVersion = 0 }), "TMF", "day", "2026-10-21", false},
		{"blank context id", mutate(func(c *TaskContext) { c.ContextID = " " }), "TMF", "day", "2026-10-21", false},
		{"blank version", mutate(func(c *TaskContext) { c.Version = "" }), "TMF", "day", "2026-10-21", false},
		{"blank task id", mutate(func(c *TaskContext) { c.TaskID = "" }), "TMF", "day", "2026-10-21", false},
		{"live mode", mutate(func(c *TaskContext) { c.Mode = "live" }), "TMF", "day", "2026-10-21", false},
		{"inactive", mutate(func(c *TaskContext) { c.Status = "paused" }), "TMF", "day", "2026-10-21", false},
		{"other product", base, "TX", "day", "2026-10-21", false},
		{"empty product", base, "", "day", "2026-10-21", false},
		{"other session", base, "TMF", "night", "2026-10-21", false},
		{"other day", base, "TMF", "day", "2026-10-22", false},
		{"two contracts", mutate(func(c *TaskContext) { c.MaximumTotalContracts = 2 }), "TMF", "day", "2026-10-21", false},
		{"zero contracts", mutate(func(c *TaskContext) { c.MaximumTotalContracts = 0 }), "TMF", "day", "2026-10-21", false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			err := ValidateTaskContext(tc.context, tc.product, tc.session, tc.asOf)
			if (err == nil) != tc.valid || err != nil && !errors.Is(err, ErrInvalid) {
				t.Fatalf("valid=%v err=%v", tc.valid, err)
			}
		})
	}
}

func TestValidateRegimeAcceptsOnlyTheFixedVocabularyWithEvidence(t *testing.T) {
	base := MarketRegime{SchemaVersion: 1, RegimeID: "regime-2026-10-21", AsOf: "2026-10-21", Product: "TMF", Session: "day", Direction: "Bull", Volatility: "Normal", Confidence: 0.7, FinalDecider: "Market Agent", Evidence: []Evidence{evidence}}
	mutate := func(change func(*MarketRegime)) MarketRegime {
		value := base
		value.Evidence = append([]Evidence{}, base.Evidence...)
		change(&value)
		return value
	}
	cases := []struct {
		name   string
		regime MarketRegime
		valid  bool
	}{
		{"valid", base, true},
		{"uncertain direction and volatility", mutate(func(r *MarketRegime) { r.Direction, r.Volatility = "uncertain", "uncertain" }), true},
		{"confidence at the bounds", mutate(func(r *MarketRegime) { r.Confidence = 1 }), true},
		{"blank id", mutate(func(r *MarketRegime) { r.RegimeID = "" }), false},
		{"other day", mutate(func(r *MarketRegime) { r.AsOf = "2026-10-20" }), false},
		{"other product", mutate(func(r *MarketRegime) { r.Product = "TX" }), false},
		{"other session", mutate(func(r *MarketRegime) { r.Session = "night" }), false},
		{"no decider", mutate(func(r *MarketRegime) { r.FinalDecider = "" }), false},
		{"lowercase direction", mutate(func(r *MarketRegime) { r.Direction = "bull" }), false},
		{"unknown volatility", mutate(func(r *MarketRegime) { r.Volatility = "Extreme" }), false},
		{"confidence above one", mutate(func(r *MarketRegime) { r.Confidence = 1.5 }), false},
		{"negative confidence", mutate(func(r *MarketRegime) { r.Confidence = -0.1 }), false},
		{"no evidence", mutate(func(r *MarketRegime) { r.Evidence = nil }), false},
		{"short digest", mutate(func(r *MarketRegime) { r.Evidence[0].SHA256 = "abc" }), false},
		{"uppercase digest", mutate(func(r *MarketRegime) { r.Evidence[0].SHA256 = strings.Repeat("A", 64) }), false},
		{"blank evidence path", mutate(func(r *MarketRegime) { r.Evidence[0].Path = " " }), false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			err := ValidateRegime(tc.regime, "TMF", "day", "2026-10-21")
			if (err == nil) != tc.valid || err != nil && !errors.Is(err, ErrInvalid) {
				t.Fatalf("valid=%v err=%v", tc.valid, err)
			}
		})
	}
}

func TestValidateContractAndEvidence(t *testing.T) {
	if err := ValidateContract(Contract{Product: "TMF", Session: "day", Frequency: "daily"}, "TMF", "day"); err != nil {
		t.Fatal(err)
	}
	for name, contract := range map[string]Contract{
		"other product": {Product: "TX", Session: "day", Frequency: "daily"},
		"other session": {Product: "TMF", Session: "night", Frequency: "daily"},
		"weekly":        {Product: "TMF", Session: "day", Frequency: "weekly"},
	} {
		if err := ValidateContract(contract, "TMF", "day"); !errors.Is(err, ErrInvalid) {
			t.Fatalf("%s: err=%v", name, err)
		}
	}
	if err := ValidateEvidence([]Evidence{evidence}); err != nil {
		t.Fatal(err)
	}
	for name, items := range map[string][]Evidence{
		"none":         nil,
		"blank type":   {{Type: "", Path: evidence.Path, SHA256: evidence.SHA256}},
		"short digest": {{Type: "x", Path: evidence.Path, SHA256: "abc"}},
		"non-hex":      {{Type: "x", Path: evidence.Path, SHA256: strings.Repeat("g", 64)}},
	} {
		if err := ValidateEvidence(items); !errors.Is(err, ErrInvalid) {
			t.Fatalf("%s: err=%v", name, err)
		}
	}
}

func TestDigestIsStableAndDateAtUsesTaipei(t *testing.T) {
	first, err := Digest(Contract{Product: "TMF", Session: "day", Frequency: "daily"})
	if err != nil || len(first) != 64 {
		t.Fatalf("digest=%q err=%v", first, err)
	}
	second, _ := Digest(Contract{Product: "TMF", Session: "day", Frequency: "daily"})
	other, _ := Digest(Contract{Product: "TMF", Session: "night", Frequency: "daily"})
	if first != second || first == other {
		t.Fatalf("digest must be deterministic and content-bound: %s %s %s", first, second, other)
	}
	if _, err = Digest(map[string]any{"bad": func() {}}); err == nil {
		t.Fatal("an unencodable value must fail")
	}
	// 23:30 UTC is already the next trading date in Taipei.
	day, err := DateAt(time.Date(2026, 10, 20, 23, 30, 0, 0, time.UTC))
	if err != nil || day != "2026-10-21" {
		t.Fatalf("day=%q err=%v", day, err)
	}
	if _, err = DateAt(time.Time{}); !errors.Is(err, ErrInvalid) {
		t.Fatalf("zero time err=%v", err)
	}
}
