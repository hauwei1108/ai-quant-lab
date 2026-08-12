package strategycatalog_test

import (
	"context"
	"encoding/json"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/contract"
	"github.com/hauwei1108/ai-quant-lab/internal/strategycatalog"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

type fakeRunner struct {
	result toolclient.Result
	calls  [][]string
}

func (f *fakeRunner) Run(_ context.Context, _ toolclient.Tool, args ...string) (toolclient.Result, error) {
	f.calls = append(f.calls, args)
	return f.result, nil
}
func envelope(command string, data any) toolclient.Result {
	return toolclient.Result{ExitCode: 0, Envelope: contract.NewEnvelope(contract.EnvelopeInput{Tool: "strategy", Command: command, Status: "ok", Data: data, Evidence: []map[string]any{{"type": "strategy", "path": "strategies/library/x/1.0.0.yaml", "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}}, Warnings: []any{}, Error: nil})}
}

func TestListParsesAndFiltersOnGoSide(t *testing.T) {
	role := "regime_specialist"
	family := "family"
	eval := "prospective_required"
	rows := []any{map[string]any{"strategy_id": "x", "version": "1.0.0", "stage": "backtested", "name": "X", "candidate_schema_version": 3, "engine_id": "engine-x", "strategy_role": role, "research_family_id": family, "evaluation_use": eval}, map[string]any{"strategy_id": "y", "version": "1.0.0", "stage": "idea", "name": "Y", "candidate_schema_version": 2, "engine_id": "engine-y", "strategy_role": nil, "research_family_id": nil, "evaluation_use": nil}}
	f := &fakeRunner{result: envelope("list", map[string]any{"count": 2, "strategies": rows})}
	c, _ := strategycatalog.NewProductionCatalog(f)
	got, err := c.List(context.Background(), strategycatalog.ListQuery{Stage: "backtested"})
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 1 || got[0].StrategyID != "x" {
		t.Fatalf("unexpected result: %#v", got)
	}
	if len(f.calls) != 1 || len(f.calls[0]) != 1 || f.calls[0][0] != "list" {
		t.Fatalf("unexpected calls: %#v", f.calls)
	}
}

func TestListAcceptsOptionalDisplayName(t *testing.T) {
	row := map[string]any{"strategy_id": "x", "version": "1.0.0", "stage": "idea", "name": nil, "candidate_schema_version": 5, "engine_id": "engine-x", "strategy_role": "return_seeking", "research_family_id": "family", "evaluation_use": "exploratory_only"}
	f := &fakeRunner{result: envelope("list", map[string]any{"count": 1, "strategies": []any{row}})}
	c, _ := strategycatalog.NewProductionCatalog(f)
	got, err := c.List(context.Background(), strategycatalog.ListQuery{})
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 1 || got[0].Name != nil {
		t.Fatalf("unexpected optional name: %#v", got)
	}
}

func validShowCandidate() map[string]any {
	return map[string]any{"candidate_schema_version": 4, "strategy_id": "x", "version": "1.0.0", "stage": "idea", "engine_id": "engine-x", "strategy_role": "regime_specialist", "market": map[string]any{"product": "TMF", "session": "day_to_night", "frequency": "daily"}}
}
func TestGetSeparatesCandidateAndLifecycleAndCopiesRaw(t *testing.T) {
	f := &fakeRunner{result: envelope("show", map[string]any{"candidate": validShowCandidate(), "lifecycle": map[string]any{"strategy_id": "x", "version": "1.0.0", "stage": "experimental_paper", "portfolio_evaluation_eligible": true, "portfolio_eligible": true, "live_eligible": false}})}
	c, _ := strategycatalog.NewProductionCatalog(f)
	got, err := c.Get(context.Background(), strategycatalog.StrategyRef{StrategyID: "x", Version: "1.0.0"})
	if err != nil {
		t.Fatal(err)
	}
	if got.CandidateStage != "idea" || got.Lifecycle.Stage != "experimental_paper" || got.PortfolioEligible != true || got.LiveEligible {
		t.Fatalf("stage or eligibility collapsed: %#v", got)
	}
	got.RawCandidate[0] = 'x'
	again, err := c.Get(context.Background(), strategycatalog.StrategyRef{StrategyID: "x", Version: "1.0.0"})
	if err != nil {
		t.Fatal(err)
	}
	if string(again.RawCandidate) == string(got.RawCandidate) {
		t.Fatal("raw candidate was not defensive")
	}
}

func TestFailClosedOnCountDuplicateIdentityAndEnvelope(t *testing.T) {
	row := map[string]any{"strategy_id": "x", "version": "1.0.0", "stage": "idea", "name": "X", "candidate_schema_version": 3, "engine_id": "e"}
	for _, tc := range []struct {
		name   string
		result toolclient.Result
	}{
		{"count", envelope("list", map[string]any{"count": 2, "strategies": []any{row}})},
		{"duplicate", envelope("list", map[string]any{"count": 2, "strategies": []any{row, row}})},
		{"status", toolclient.Result{ExitCode: 0, Envelope: contract.NewEnvelope(contract.EnvelopeInput{Tool: "strategy", Command: "list", Status: "error", Data: map[string]any{}, Evidence: []map[string]any{}, Warnings: []any{}, Error: "bad"})}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			c, _ := strategycatalog.NewProductionCatalog(&fakeRunner{result: tc.result})
			if _, err := c.List(context.Background(), strategycatalog.ListQuery{}); err == nil {
				t.Fatal("expected fail closed")
			}
		})
	}

	bad := validShowCandidate()
	bad["strategy_id"] = "other"
	f := &fakeRunner{result: envelope("show", map[string]any{"candidate": bad, "lifecycle": map[string]any{"strategy_id": "x", "version": "1.0.0", "stage": "idea", "portfolio_evaluation_eligible": false, "portfolio_eligible": false, "live_eligible": false}})}
	c, _ := strategycatalog.NewProductionCatalog(f)
	if _, err := c.Get(context.Background(), strategycatalog.StrategyRef{StrategyID: "x", Version: "1.0.0"}); err == nil {
		t.Fatal("expected identity mismatch")
	}
}

func TestRawCandidateIsValidJSON(t *testing.T) {
	f := &fakeRunner{result: envelope("show", map[string]any{"candidate": validShowCandidate(), "lifecycle": map[string]any{"strategy_id": "x", "version": "1.0.0", "stage": "idea", "portfolio_evaluation_eligible": false, "portfolio_eligible": false, "live_eligible": false}})}
	c, _ := strategycatalog.NewProductionCatalog(f)
	got, err := c.Get(context.Background(), strategycatalog.StrategyRef{StrategyID: "x", Version: "1.0.0"})
	if err != nil {
		t.Fatal(err)
	}
	var v map[string]any
	if err := json.Unmarshal(got.RawCandidate, &v); err != nil {
		t.Fatal(err)
	}
}

func TestListAcceptsLiveEligibleStage(t *testing.T) {
	row := map[string]any{"strategy_id": "x", "version": "1.0.0", "stage": "live_eligible", "name": "X", "candidate_schema_version": 3, "engine_id": "e", "strategy_role": "return_seeking"}
	f := &fakeRunner{result: envelope("list", map[string]any{"count": 1, "strategies": []any{row}})}
	c, _ := strategycatalog.NewProductionCatalog(f)
	got, err := c.List(context.Background(), strategycatalog.ListQuery{Stage: "live_eligible"})
	if err != nil || len(got) != 1 || got[0].Stage != "live_eligible" {
		t.Fatalf("live_eligible rejected: %#v, %v", got, err)
	}
}

func TestGetRejectsInvalidEvidenceSHA256(t *testing.T) {
	f := &fakeRunner{result: envelope("show", map[string]any{"candidate": validShowCandidate(), "lifecycle": map[string]any{"strategy_id": "x", "version": "1.0.0", "stage": "live_eligible", "portfolio_evaluation_eligible": false, "portfolio_eligible": false, "live_eligible": true}})}
	f.result.Envelope.Evidence = []map[string]any{{"type": "strategy", "path": "x", "sha256": "ABC"}}
	c, _ := strategycatalog.NewProductionCatalog(f)
	if _, err := c.Get(context.Background(), strategycatalog.StrategyRef{StrategyID: "x", Version: "1.0.0"}); err == nil {
		t.Fatal("expected invalid evidence sha256 rejection")
	}
}

func TestSchemaV3AndLaterRequireValidStrategyRole(t *testing.T) {
	for _, tc := range []struct {
		name string
		role any
	}{
		{name: "missing", role: nil},
		{name: "wrong_type", role: 42},
		{name: "unsupported", role: "alpha"},
	} {
		t.Run("show_"+tc.name, func(t *testing.T) {
			candidate := validShowCandidate()
			candidate["candidate_schema_version"] = 3
			if tc.role == nil {
				delete(candidate, "strategy_role")
			} else {
				candidate["strategy_role"] = tc.role
			}
			result := envelope("show", map[string]any{
				"candidate": candidate,
				"lifecycle": map[string]any{"strategy_id": "x", "version": "1.0.0", "stage": "idea", "portfolio_evaluation_eligible": false, "portfolio_eligible": false, "live_eligible": false},
			})
			catalog, _ := strategycatalog.NewProductionCatalog(&fakeRunner{result: result})
			if _, err := catalog.Get(context.Background(), strategycatalog.StrategyRef{StrategyID: "x", Version: "1.0.0"}); err == nil {
				t.Fatal("expected invalid strategy_role rejection")
			}
		})

		t.Run("list_"+tc.name, func(t *testing.T) {
			row := map[string]any{"strategy_id": "x", "version": "1.0.0", "stage": "idea", "name": "X", "candidate_schema_version": 3, "engine_id": "e"}
			if tc.role != nil {
				row["strategy_role"] = tc.role
			}
			result := envelope("list", map[string]any{"count": 1, "strategies": []any{row}})
			catalog, _ := strategycatalog.NewProductionCatalog(&fakeRunner{result: result})
			if _, err := catalog.List(context.Background(), strategycatalog.ListQuery{}); err == nil {
				t.Fatal("expected invalid strategy_role rejection")
			}
		})
	}
}
