package strategyeval_test

import (
	"context"
	"errors"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/contract"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
	"github.com/hauwei1108/ai-quant-lab/internal/strategyeval"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

func TestAdapterEvaluatesResearchDryRunAndPreservesEvidence(t *testing.T) {
	runner := fakeRunner{result: validResult()}
	source := strategyeval.NewAdapter(&runner)
	request := validRequest()

	got, err := source.Evaluate(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	if runner.request != (toolclient.StrategyEvaluateRequest{StrategyID: "alpha", StrategyVersion: "1", Product: "TMF", ConfigPath: "workspace/configs/alpha.yaml", AsOf: "2026-08-09"}) {
		t.Fatalf("runner request = %#v", runner.request)
	}
	if got.Identity != request.Identity || got.Product != request.Product || got.Session != request.Session || got.AsOf != request.AsOf {
		t.Fatalf("identity = %#v", got)
	}
	if got.Signal != (runtimeintegration.EvaluatedSignal{Raw: "long", Effective: "flat"}) {
		t.Fatalf("signal = %#v", got.Signal)
	}
	if got.Authority != runtimeintegration.ResearchDryRunAuthority() || len(got.Evidence) != 1 {
		t.Fatalf("authority/evidence = %#v/%#v", got.Authority, got.Evidence)
	}
}

func TestAdapterRejectsProcessOrEnvelopeFailure(t *testing.T) {
	cases := []struct {
		name   string
		result toolclient.Result
		want   error
	}{
		{name: "nonzero exit", result: toolclient.Result{Envelope: validEnvelope(), ExitCode: 4}, want: strategyeval.ErrEvaluationFailed},
		{name: "error status", result: toolclient.Result{Envelope: func() contract.Envelope { e := validEnvelope(); e.Status = "error"; return e }(), ExitCode: 0}, want: strategyeval.ErrEvaluationFailed},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			_, err := strategyeval.NewAdapter(&fakeRunner{result: tc.result}).Evaluate(context.Background(), validRequest())
			if !errors.Is(err, tc.want) {
				t.Fatalf("error = %v, want errors.Is(%v)", err, tc.want)
			}
		})
	}
}

func TestAdapterPreservesForeignOpeningGapGuardInEvaluatedSignal(t *testing.T) {
	e := validEnvelope()
	e.Data.(map[string]any)["opening_gap_guard"] = map[string]any{
		"execution_date": "2026-08-09", "contract": "202609", "prior_close": 45000.0, "maximum_directional_gap_return": 0.01,
	}
	got, err := strategyeval.NewAdapter(&fakeRunner{result: toolclient.Result{Envelope: e}}).Evaluate(context.Background(), validRequest())
	if err != nil {
		t.Fatal(err)
	}
	if got.Signal.OpeningGapGuard == nil || *got.Signal.OpeningGapGuard != (runtime.OpeningGapGuard{ExecutionDate: "2026-08-09", Contract: "202609", PriorClose: 45000, MaximumDirectionalGapReturn: 0.01}) {
		t.Fatalf("guard=%#v", got.Signal.OpeningGapGuard)
	}
}

func TestAdapterRejectsDomainIdentityWindowEvidenceAndAuthorityEscalation(t *testing.T) {
	cases := []struct {
		name string
		edit func(*contract.Envelope)
		want error
	}{
		{"identity mismatch", func(e *contract.Envelope) { e.Data.(map[string]any)["strategy_version"] = "2" }, strategyeval.ErrIdentityMismatch},
		{"window mismatch", func(e *contract.Envelope) { e.Data.(map[string]any)["as_of"] = "2026-08-08" }, strategyeval.ErrWindowMismatch},
		{"authority escalation", func(e *contract.Envelope) { e.Data.(map[string]any)["risk_approved"] = true }, strategyeval.ErrAuthorityEscalation},
		{"invalid evidence", func(e *contract.Envelope) { e.Evidence[0]["sha256"] = "bad" }, strategyeval.ErrEvidenceInvalid},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			e := validEnvelope()
			tc.edit(&e)
			_, err := strategyeval.NewAdapter(&fakeRunner{result: toolclient.Result{Envelope: e}}).Evaluate(context.Background(), validRequest())
			if !errors.Is(err, tc.want) {
				t.Fatalf("error = %v, want errors.Is(%v)", err, tc.want)
			}
		})
	}
}

func TestAdapterRejectsUnknownAndWrittenArtifact(t *testing.T) {
	for _, name := range []string{"unknown data", "artifact written"} {
		t.Run(name, func(t *testing.T) {
			e := validEnvelope()
			if name == "unknown data" {
				e.Data.(map[string]any)["unexpected"] = true
			} else {
				e.Data.(map[string]any)["artifact"] = "workspace/signals/x.json"
			}
			_, err := strategyeval.NewAdapter(&fakeRunner{result: toolclient.Result{Envelope: e}}).Evaluate(context.Background(), validRequest())
			if !errors.Is(err, strategyeval.ErrInvalidResponse) {
				t.Fatalf("error = %v", err)
			}
		})
	}
}

func TestAdapterRejectsSignalTypeMismatchAndNonBooleanAuthority(t *testing.T) {
	for _, edit := range []func(map[string]any){
		func(data map[string]any) { data["raw_signal"] = 7 },
		func(data map[string]any) { data["risk_approved"] = "false" },
	} {
		e := validEnvelope()
		edit(e.Data.(map[string]any))
		_, err := strategyeval.NewAdapter(&fakeRunner{result: toolclient.Result{Envelope: e}}).Evaluate(context.Background(), validRequest())
		if !errors.Is(err, strategyeval.ErrInvalidResponse) {
			t.Fatalf("error = %v", err)
		}
	}
}

func TestAdapterAcceptsMarketManifestEvidenceMetadataWithoutMappingIt(t *testing.T) {
	e := validEnvelope()
	e.Evidence[0]["manifest_sha256"] = "fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210"
	e.Evidence[0]["data_path"] = "workspace/data/market-manifest.json"

	got, err := strategyeval.NewAdapter(&fakeRunner{result: toolclient.Result{Envelope: e}}).Evaluate(context.Background(), validRequest())
	if err != nil {
		t.Fatal(err)
	}
	if got.Evidence[0] != (runtimeintegration.EvidenceReference{Type: "strategy", Path: "strategies/library/alpha/1.yaml", SHA256: "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}) {
		t.Fatalf("evidence = %#v", got.Evidence)
	}
}

func TestAdapterRejectsMalformedMarketManifestEvidenceMetadata(t *testing.T) {
	for _, edit := range []func(map[string]any){
		func(item map[string]any) { item["manifest_sha256"] = "bad" },
		func(item map[string]any) { item["manifest_sha256"] = 7 },
		func(item map[string]any) { item["data_path"] = 7 },
	} {
		e := validEnvelope()
		edit(e.Evidence[0])
		_, err := strategyeval.NewAdapter(&fakeRunner{result: toolclient.Result{Envelope: e}}).Evaluate(context.Background(), validRequest())
		if !errors.Is(err, strategyeval.ErrEvidenceInvalid) {
			t.Fatalf("error = %v", err)
		}
	}
}

type fakeRunner struct {
	result  toolclient.Result
	err     error
	request toolclient.StrategyEvaluateRequest
}

func (f *fakeRunner) Evaluate(_ context.Context, request toolclient.StrategyEvaluateRequest) (toolclient.Result, error) {
	f.request = request
	return f.result, f.err
}

func validRequest() runtimeintegration.EvaluationRequest {
	return runtimeintegration.EvaluationRequest{Identity: runtimeintegration.StrategyIdentity{ID: "alpha", Version: "1", DefinitionPath: "strategies/library/alpha/1.yaml"}, Product: "TMF", Session: "day", AsOf: "2026-08-09", ConfigPath: "workspace/configs/alpha.yaml"}
}

func validResult() toolclient.Result {
	return toolclient.Result{Envelope: validEnvelope(), ExitCode: 0}
}

func validEnvelope() contract.Envelope {
	return contract.NewEnvelope(contract.EnvelopeInput{Tool: "strategy", Command: "evaluate", RunID: "run-1", Timestamp: "2026-08-09T00:00:00+08:00", Status: "ok", Data: map[string]any{
		"signal_id": "sig-1", "strategy_id": "alpha", "strategy_version": "1", "strategy_stage": "validated_candidate", "purpose": "research", "as_of": "2026-08-09", "raw_signal": "long", "effective_signal": "flat",
		"signal_runtime_window": map[string]any{"as_of": "2026-08-09", "historical_config_unchanged": true, "market_data_cutoff": "2026-08-09", "prospective_extension_requested": false, "operational_session_evidence_used": false, "prospective_extension_used": false},
		"portfolio_eligible":    false, "portfolio_decision": false, "risk_approved": false, "execution_authorized": false, "dry_run": true, "artifact": nil, "sha256": nil,
	}, Evidence: []map[string]any{{"type": "strategy", "path": "strategies/library/alpha/1.yaml", "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}}, Warnings: []any{}, Error: nil})
}
