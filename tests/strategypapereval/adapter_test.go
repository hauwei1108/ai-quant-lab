package strategypapereval_test

import (
	"context"
	"errors"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/contract"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
	"github.com/hauwei1108/ai-quant-lab/internal/strategypapereval"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

const testSHA = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"

func TestAdapterBindsProspectivePaperEvaluationAndReadOnlyAuthority(t *testing.T) {
	runner := &fakeRunner{result: toolclient.Result{ExitCode: 0, Envelope: paperEnvelope()}}
	request := paperRequest()
	source := strategypapereval.NewAdapter(runner)

	got, err := source.EvaluatePaper(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	wantRunnerRequest := toolclient.StrategyPaperEvaluateRequest{
		StrategyID: "alpha", StrategyVersion: "1", Product: "TMF", ConfigPath: "workspace/config.yaml",
		AsOf: "2026-08-12", MarketRegimePath: "workspace/regime.json",
	}
	if runner.request != wantRunnerRequest {
		t.Fatalf("runner request = %#v, want %#v", runner.request, wantRunnerRequest)
	}
	if got.Identity != request.Identity || got.Product != "TMF" || got.Session != "day" || got.AsOf != request.AsOf {
		t.Fatalf("identity = %#v", got)
	}
	if got.Signal.Raw != "long" || got.Signal.Effective != "long" || got.Authority != runtimeintegration.PaperReadOnlyAuthority() || len(got.Evidence) != 2 {
		t.Fatalf("paper evaluation = %#v", got)
	}
}

func TestAdapterRejectsPaperFreshnessAuthorityArtifactAndGuardMismatch(t *testing.T) {
	cases := []struct {
		name string
		edit func(map[string]any, *contract.Envelope)
	}{
		{name: "dry run", edit: func(data map[string]any, _ *contract.Envelope) { data["dry_run"] = true }},
		{name: "stale cutoff", edit: func(data map[string]any, _ *contract.Envelope) {
			data["signal_runtime_window"].(map[string]any)["market_data_cutoff"] = "2026-08-11"
		}},
		{name: "missing artifact", edit: func(data map[string]any, _ *contract.Envelope) { data["artifact"] = "" }},
		{name: "invalid evidence", edit: func(_ map[string]any, envelope *contract.Envelope) { envelope.Evidence[0]["sha256"] = "bad" }},
		{name: "invalid guard", edit: func(data map[string]any, _ *contract.Envelope) {
			data["opening_gap_guard"] = map[string]any{"execution_date": "2026-08-11", "contract": "202609", "prior_close": 45000.0, "maximum_directional_gap_return": 0.01}
		}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			envelope := paperEnvelope()
			tc.edit(envelope.Data.(map[string]any), &envelope)
			_, err := strategypapereval.NewAdapter(&fakeRunner{result: toolclient.Result{ExitCode: 0, Envelope: envelope}}).EvaluatePaper(context.Background(), paperRequest())
			if !errors.Is(err, strategypapereval.ErrInvalidResponse) {
				t.Fatalf("error = %v", err)
			}
		})
	}
}

func TestAdapterPreservesForeignOpeningGapGuard(t *testing.T) {
	envelope := paperEnvelope()
	envelope.Data.(map[string]any)["strategy_id"] = runtime.ForeignPositioningStrategyID
	envelope.Data.(map[string]any)["opening_gap_guard"] = map[string]any{
		"execution_date": "2026-08-12", "contract": "202609", "prior_close": 45000.0, "maximum_directional_gap_return": 0.01,
	}
	request := paperRequest()
	request.Identity.ID = runtime.ForeignPositioningStrategyID
	got, err := strategypapereval.NewAdapter(&fakeRunner{result: toolclient.Result{ExitCode: 0, Envelope: envelope}}).EvaluatePaper(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	if got.Signal.OpeningGapGuard == nil || got.Signal.OpeningGapGuard.ExecutionDate != "2026-08-12" {
		t.Fatalf("guard = %#v", got.Signal.OpeningGapGuard)
	}
}

type fakeRunner struct {
	result  toolclient.Result
	request toolclient.StrategyPaperEvaluateRequest
}

func (f *fakeRunner) EvaluatePaper(_ context.Context, request toolclient.StrategyPaperEvaluateRequest) (toolclient.Result, error) {
	f.request = request
	return f.result, nil
}

func paperRequest() runtimeintegration.PaperEvaluationRequest {
	return runtimeintegration.PaperEvaluationRequest{
		EvaluationRequest: runtimeintegration.EvaluationRequest{
			Identity: runtimeintegration.StrategyIdentity{ID: "alpha", Version: "1", DefinitionPath: "strategies/library/alpha/1.yaml"},
			Product:  "TMF", Session: "day", AsOf: "2026-08-12", ConfigPath: "workspace/config.yaml",
		},
		MarketRegimePath: "workspace/regime.json",
	}
}

func paperEnvelope() contract.Envelope {
	return contract.NewEnvelope(contract.EnvelopeInput{
		Tool: "strategy", Command: "evaluate", RunID: "paper-evaluate", Timestamp: "2026-08-12T08:46:00+08:00", Status: "ok",
		Data: map[string]any{
			"signal_id": "sig-paper-1", "strategy_id": "alpha", "strategy_version": "1", "strategy_stage": "paper", "purpose": "paper", "as_of": "2026-08-12", "data_product": "TMF", "raw_signal": "long", "effective_signal": "long",
			"signal_runtime_window": map[string]any{"as_of": "2026-08-12", "market_data_cutoff": "2026-08-12", "historical_config_unchanged": true, "prospective_extension_requested": true, "operational_session_evidence_used": false, "prospective_extension_used": true, "config_start_date": "2026-01-01", "config_end_date": "2026-08-11"},
			"portfolio_eligible":    true, "portfolio_decision": false, "risk_approved": false, "execution_authorized": false, "dry_run": false, "artifact": "workspace/signals/2026-08-12/sig-paper-1.json", "sha256": testSHA,
		},
		Evidence: []map[string]any{{"type": "strategy", "path": "strategies/library/alpha/1.yaml", "sha256": testSHA}, {"type": "market_agent_regime", "path": "workspace/regime.json", "sha256": testSHA}},
		Warnings: []any{}, Error: nil,
	})
}
