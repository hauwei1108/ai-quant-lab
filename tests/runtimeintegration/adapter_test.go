package runtimeintegration_test

import (
	"context"
	"errors"
	"strings"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/marketdata"
	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
)

const testSHA = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"

func TestAdapterSnapshotSupportsRequiredSessionsAndDeterministicIdentity(t *testing.T) {
	for _, tc := range []struct {
		name   string
		lease  policylease.Lease
		market marketdata.Session
		frame  string
	}{
		{name: "day", lease: lease("day"), market: marketdata.SessionDay, frame: "day"},
		{name: "night", lease: lease("night"), market: marketdata.SessionNight, frame: "night"},
		{name: "cross midnight", lease: lease("cross_midnight"), market: marketdata.SessionAll, frame: "cross_midnight"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			data := &fakeMarketData{summary: marketdata.Summary{
				Product: marketdata.ProductTMF, Date: "2026-08-09", RequestedSession: tc.market,
				SessionComplete: true, Evidence: []marketdata.Evidence{{Type: "market_summary", Path: "summary.json", SHA256: testSHA}},
			}}
			adapter := newAdapter(t, data, &fakeEvaluationSource{}, nil)
			got, err := adapter.Snapshot(context.Background(), tc.lease)
			if err != nil {
				t.Fatal(err)
			}
			if got.Product != "TMF" || got.Session != tc.frame || got.AsOf != "2026-08-09" || len(got.Evidence) != 1 {
				t.Fatalf("frame = %#v", got)
			}
			if got.FrameID == "" {
				t.Fatal("missing deterministic frame identity")
			}
			again, err := adapter.Snapshot(context.Background(), tc.lease)
			if err != nil || again.FrameID != got.FrameID {
				t.Fatalf("same input changed identity: %#v, %v", again, err)
			}
		})
	}
}

func TestAdapterCalculatePreservesAllocationOrderAndMapsSignals(t *testing.T) {
	source := &fakeEvaluationSource{results: map[string]runtimeintegration.EvaluationResult{
		"alpha\x001": result("alpha", "1", "long"),
		"beta\x002":  result("beta", "2", "short"),
		"gamma\x003": result("gamma", "3", "flat"),
	}}
	adapter := newAdapter(t, &fakeMarketData{}, source, []runtimeintegration.StrategyConfiguration{
		{Identity: runtimeintegration.StrategyIdentity{ID: "alpha", Version: "1", DefinitionPath: "strategies/alpha.yaml"}, ConfigPath: "configs/alpha.yaml"},
		{Identity: runtimeintegration.StrategyIdentity{ID: "beta", Version: "2", DefinitionPath: "strategies/beta.yaml"}, ConfigPath: "configs/beta.yaml"},
		{Identity: runtimeintegration.StrategyIdentity{ID: "gamma", Version: "3", DefinitionPath: "strategies/gamma.yaml"}, ConfigPath: "configs/gamma.yaml"},
	})
	frame := runtime.MarketFrame{FrameID: "frame", Product: "TMF", Session: "day", AsOf: "2026-08-09", Evidence: []runtime.SourceEvidence{{Type: "market_summary", Path: "summary.json", SHA256: testSHA}}}
	got, err := adapter.Calculate(context.Background(), frame, []policylease.StrategyAllocation{
		{StrategyID: "gamma", StrategyVersion: "3"}, {StrategyID: "alpha", StrategyVersion: "1"}, {StrategyID: "beta", StrategyVersion: "2"},
	})
	if err != nil {
		t.Fatal(err)
	}
	if got[0].StrategyID != "gamma" || got[0].Direction != 0 || got[1].StrategyID != "alpha" || got[1].Direction != 1 || got[2].Direction != -1 {
		t.Fatalf("signals = %#v", got)
	}
	if strings.Join(source.requests, ",") != "gamma,alpha,beta" {
		t.Fatalf("requests = %v", source.requests)
	}
}

func TestAdapterFailsClosedForInvalidMarketAndEvaluationContracts(t *testing.T) {
	validSummary := marketdata.Summary{Product: marketdata.ProductTMF, Date: "2026-08-09", RequestedSession: marketdata.SessionDay, SessionComplete: true, Evidence: []marketdata.Evidence{{Type: "market_summary", Path: "summary.json", SHA256: testSHA}}}
	for _, tc := range []struct {
		name   string
		data   marketdata.Summary
		source *fakeEvaluationSource
		want   string
	}{
		{name: "missing evidence", data: func() marketdata.Summary { s := validSummary; s.Evidence = nil; return s }(), want: "summary"},
		{name: "wrong product", data: func() marketdata.Summary { s := validSummary; s.Product = marketdata.ProductTX; return s }(), want: "lease/request"},
		{name: "wrong session", data: func() marketdata.Summary { s := validSummary; s.RequestedSession = marketdata.SessionNight; return s }(), want: "lease/request"},
		{name: "wrong identity", data: validSummary, source: &fakeEvaluationSource{resultOverride: func(r runtimeintegration.EvaluationResult) runtimeintegration.EvaluationResult {
			r.Identity.ID = "other"
			return r
		}}, want: "identity"},
		{name: "wrong evaluation product", data: validSummary, source: &fakeEvaluationSource{resultOverride: func(r runtimeintegration.EvaluationResult) runtimeintegration.EvaluationResult {
			r.Product = "TX"
			return r
		}}, want: "identity"},
		{name: "wrong evaluation session", data: validSummary, source: &fakeEvaluationSource{resultOverride: func(r runtimeintegration.EvaluationResult) runtimeintegration.EvaluationResult {
			r.Session = "night"
			return r
		}}, want: "identity"},
		{name: "wrong evaluation as-of", data: validSummary, source: &fakeEvaluationSource{resultOverride: func(r runtimeintegration.EvaluationResult) runtimeintegration.EvaluationResult {
			r.AsOf = "2026-08-08"
			return r
		}}, want: "identity"},
		{name: "wrong window", data: validSummary, source: &fakeEvaluationSource{resultOverride: func(r runtimeintegration.EvaluationResult) runtimeintegration.EvaluationResult {
			r.Window.HistoricalConfigUnchanged = false
			return r
		}}, want: "window"},
		{name: "wrong authority", data: validSummary, source: &fakeEvaluationSource{resultOverride: func(r runtimeintegration.EvaluationResult) runtimeintegration.EvaluationResult {
			r.Authority.DryRun = false
			return r
		}}, want: "authority"},
		{name: "missing evaluation evidence", data: validSummary, source: &fakeEvaluationSource{resultOverride: func(r runtimeintegration.EvaluationResult) runtimeintegration.EvaluationResult {
			r.Evidence = nil
			return r
		}}, want: "evidence"},
		{name: "invalid signal", data: validSummary, source: &fakeEvaluationSource{resultOverride: func(r runtimeintegration.EvaluationResult) runtimeintegration.EvaluationResult {
			r.Signal.Effective = "buy"
			return r
		}}, want: "signal"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			source := tc.source
			if source == nil {
				source = &fakeEvaluationSource{}
			}
			adapter := newAdapter(t, &fakeMarketData{summary: tc.data}, source, []runtimeintegration.StrategyConfiguration{{Identity: runtimeintegration.StrategyIdentity{ID: "alpha", Version: "1", DefinitionPath: "strategies/alpha.yaml"}, ConfigPath: "configs/alpha.yaml"}})
			if tc.source == nil {
				if _, err := adapter.Snapshot(context.Background(), lease("day")); err == nil || !strings.Contains(err.Error(), tc.want) {
					t.Fatalf("snapshot error = %v", err)
				}
				return
			}
			frame := runtime.MarketFrame{FrameID: "frame", Product: "TMF", Session: "day", AsOf: "2026-08-09", Evidence: []runtime.SourceEvidence{{Type: "market_summary", Path: "summary.json", SHA256: testSHA}}}
			if _, err := adapter.Calculate(context.Background(), frame, []policylease.StrategyAllocation{{StrategyID: "alpha", StrategyVersion: "1"}}); err == nil || !strings.Contains(err.Error(), tc.want) {
				t.Fatalf("calculate error = %v", err)
			}
		})
	}
}

func TestAdapterFailsClosedForDuplicateOrMissingConfigurationAndSourceErrors(t *testing.T) {
	if _, err := runtimeintegration.NewAdapter(marketdata.ProductTMF, &fakeMarketData{}, &fakeEvaluationSource{}, []runtimeintegration.StrategyConfiguration{{Identity: runtimeintegration.StrategyIdentity{ID: "a", Version: "1"}}, {Identity: runtimeintegration.StrategyIdentity{ID: "a", Version: "1"}}}); err == nil {
		t.Fatal("duplicate configuration accepted")
	}
	adapter := newAdapter(t, &fakeMarketData{}, &fakeEvaluationSource{}, nil)
	frame := runtime.MarketFrame{FrameID: "frame", Product: "TMF", Session: "day", AsOf: "2026-08-09", Evidence: []runtime.SourceEvidence{{Type: "market_summary", Path: "summary.json", SHA256: testSHA}}}
	if _, err := adapter.Calculate(context.Background(), frame, []policylease.StrategyAllocation{{StrategyID: "missing", StrategyVersion: "1"}}); err == nil {
		t.Fatal("missing configuration accepted")
	}
	if _, err := newAdapterWithSourceError(t); !errors.Is(err, errSource) {
		t.Fatalf("source error = %v", err)
	}
}

func newAdapter(t *testing.T, data marketdata.Data, source runtimeintegration.EvaluationSource, configs []runtimeintegration.StrategyConfiguration) *runtimeintegration.Adapter {
	t.Helper()
	adapter, err := runtimeintegration.NewAdapter(marketdata.ProductTMF, data, source, configs)
	if err != nil {
		t.Fatal(err)
	}
	return adapter
}

func newAdapterWithSourceError(t *testing.T) (runtimeintegration.EvaluationResult, error) {
	t.Helper()
	adapter := newAdapter(t, &fakeMarketData{}, &fakeEvaluationSource{err: errSource}, []runtimeintegration.StrategyConfiguration{{Identity: runtimeintegration.StrategyIdentity{ID: "alpha", Version: "1", DefinitionPath: "strategies/alpha.yaml"}, ConfigPath: "configs/alpha.yaml"}})
	frame := runtime.MarketFrame{FrameID: "frame", Product: "TMF", Session: "day", AsOf: "2026-08-09", Evidence: []runtime.SourceEvidence{{Type: "market_summary", Path: "summary.json", SHA256: testSHA}}}
	returned, err := adapter.Calculate(context.Background(), frame, []policylease.StrategyAllocation{{StrategyID: "alpha", StrategyVersion: "1"}})
	return func() runtimeintegration.EvaluationResult {
		if len(returned) == 0 {
			return runtimeintegration.EvaluationResult{}
		}
		return runtimeintegration.EvaluationResult{}
	}(), err
}

func lease(session string) policylease.Lease {
	return policylease.Lease{Session: policylease.Session(session)}
}
func result(id, version, signal string) runtimeintegration.EvaluationResult {
	return runtimeintegration.EvaluationResult{Identity: runtimeintegration.StrategyIdentity{ID: id, Version: version, DefinitionPath: "strategies/" + id + ".yaml"}, Product: "TMF", Session: "day", AsOf: "2026-08-09", Window: runtimeintegration.EvaluationWindow{ConfigStartDate: "2026-01-01", ConfigEndDate: "2026-08-09", MarketDataCutoff: "2026-08-09", HistoricalConfigUnchanged: true}, Signal: runtimeintegration.EvaluatedSignal{Raw: signal, Effective: signal}, Authority: runtimeintegration.ResearchDryRunAuthority(), Evidence: []runtimeintegration.EvidenceReference{{Type: "strategy_evaluate", Path: "evaluate.json", SHA256: testSHA}}}
}

type fakeMarketData struct {
	summary  marketdata.Summary
	err      error
	sessions []marketdata.Session
}

func (f *fakeMarketData) Status(context.Context, marketdata.Product) (marketdata.Status, error) {
	return marketdata.Status{}, nil
}
func (f *fakeMarketData) Summary(_ context.Context, product marketdata.Product, session marketdata.Session) (marketdata.Summary, error) {
	if f.err != nil {
		return marketdata.Summary{}, f.err
	}
	s := f.summary
	if s.Product == "" {
		s.Product = product
	}
	if s.RequestedSession == "" {
		s.RequestedSession = session
	}
	return s, nil
}

type fakeEvaluationSource struct {
	results        map[string]runtimeintegration.EvaluationResult
	resultOverride func(runtimeintegration.EvaluationResult) runtimeintegration.EvaluationResult
	err            error
	requests       []string
}

func (f *fakeEvaluationSource) Evaluate(_ context.Context, request runtimeintegration.EvaluationRequest) (runtimeintegration.EvaluationResult, error) {
	if f.err != nil {
		return runtimeintegration.EvaluationResult{}, f.err
	}
	f.requests = append(f.requests, request.Identity.ID)
	got := f.results[request.Identity.ID+"\x00"+request.Identity.Version]
	if got.Identity.ID == "" {
		got = result(request.Identity.ID, request.Identity.Version, "flat")
		got.Identity = request.Identity
		got.Product = request.Product
		got.Session = request.Session
		got.AsOf = request.AsOf
	}
	if f.resultOverride != nil {
		got = f.resultOverride(got)
	}
	return got, nil
}

var errSource = errors.New("source failed")
