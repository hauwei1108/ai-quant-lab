package paperday

import (
	"context"
	"os"
	"path/filepath"
	"runtime"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/contract"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
	"gopkg.in/yaml.v3"
)

type shadowRunner struct {
	results []toolclient.Result
	calls   int
}

func (runner *shadowRunner) Run(_ context.Context, _ toolclient.Tool, _ ...string) (toolclient.Result, error) {
	result := runner.results[runner.calls]
	runner.calls++
	return result, nil
}

func writeShadowSpec(t *testing.T, root string) {
	t.Helper()
	repository := repositoryRoot(t)
	for _, relative := range []string{regimeShadowSpecPath, "rules/calendars/taifex-2026.json"} {
		raw, err := os.ReadFile(filepath.Join(repository, filepath.FromSlash(relative)))
		if err != nil {
			t.Fatal(err)
		}
		path := filepath.Join(root, filepath.FromSlash(relative))
		if err = os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
			t.Fatal(err)
		}
		if err = os.WriteFile(path, raw, 0o640); err != nil {
			t.Fatal(err)
		}
	}
}

func repositoryRoot(t *testing.T) string {
	t.Helper()
	_, source, _, _ := runtime.Caller(0)
	return filepath.Clean(filepath.Join(filepath.Dir(source), "..", ".."))
}

func envelope(command string, data map[string]any) toolclient.Result {
	return toolclient.Result{ExitCode: 0, Envelope: contract.Envelope{SchemaVersion: "1", Tool: "market", Command: command, RunID: "fixture", Timestamp: "2026-09-23T08:15:00+08:00", Status: "ok", Data: data, Evidence: []map[string]any{{"type": "fixture", "path": "fixture.json", "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}}, Warnings: []any{}, Error: nil}}
}

func TestRegimeShadowObservesTXStateWithoutSelectionAuthority(t *testing.T) {
	root := t.TempDir()
	writeShadowSpec(t, root)
	runner := &shadowRunner{results: []toolclient.Result{
		envelope("summary", map[string]any{"product": "TX", "requested_session": "day", "date": "2026-09-22", "session_complete": true, "sessions": map[string]any{"position": map[string]any{"close": 106.0}}}),
		envelope("indicators", map[string]any{"product": "TX", "session": "day", "data_end": "2026-09-22", "latest_close": 106.0, "indicators": map[string]any{"sma120": 100.0, "return60": 0.06, "volatility20": 0.20, "volatility20_p30_252": 0.15, "volatility20_p70_252": 0.30}}),
	}}
	active := &papercontract.MarketRegime{Direction: "Bull", Volatility: "High"}
	result := ObserveRegimeShadow(context.Background(), root, "2026-09-23", active, runner)
	if result.Status != "observed" || result.Direction != "Bull" || result.Volatility != "Normal" || result.DirectionMatch == nil || !*result.DirectionMatch || result.VolatilityMatch == nil || *result.VolatilityMatch || result.SelectorEffect != "none" || result.PaperEffect != "none" || result.LiveEffect != "none" {
		t.Fatalf("unexpected shadow observation: %+v", result)
	}
}

func TestRegimeShadowMissingIndicatorIsNonBlockingNotObserved(t *testing.T) {
	root := t.TempDir()
	writeShadowSpec(t, root)
	runner := &shadowRunner{results: []toolclient.Result{
		envelope("summary", map[string]any{"product": "TX", "requested_session": "day", "date": "2026-09-22", "session_complete": true, "sessions": map[string]any{"position": map[string]any{"close": 106.0}}}),
		envelope("indicators", map[string]any{"product": "TX", "session": "day", "data_end": "2026-09-22", "latest_close": 106.0, "indicators": map[string]any{"sma120": 100.0}}),
	}}
	result := ObserveRegimeShadow(context.Background(), root, "2026-09-23", nil, runner)
	if result.Status != "not_observed" || result.Reason != "shadow_market_evidence_incomplete" || result.SelectorEffect != "none" {
		t.Fatalf("missing evidence changed authority: %+v", result)
	}
}

func TestRegimeShadowRejectsStaleOrNonPositiveEvidence(t *testing.T) {
	for name, fixture := range map[string]struct {
		summaryDate string
		volatility  float64
		want        string
	}{
		"stale prior date":    {summaryDate: "2026-09-21", volatility: 0.20, want: "shadow_source_date_invalid"},
		"negative volatility": {summaryDate: "2026-09-22", volatility: -0.20, want: "shadow_market_evidence_incomplete"},
	} {
		t.Run(name, func(t *testing.T) {
			root := t.TempDir()
			writeShadowSpec(t, root)
			runner := &shadowRunner{results: []toolclient.Result{
				envelope("summary", map[string]any{"product": "TX", "requested_session": "day", "date": fixture.summaryDate, "session_complete": true, "sessions": map[string]any{"position": map[string]any{"close": 106.0}}}),
				envelope("indicators", map[string]any{"product": "TX", "session": "day", "data_end": fixture.summaryDate, "latest_close": 106.0, "indicators": map[string]any{"sma120": 100.0, "return60": 0.06, "volatility20": fixture.volatility, "volatility20_p30_252": 0.15, "volatility20_p70_252": 0.30}}),
			}}
			result := ObserveRegimeShadow(context.Background(), root, "2026-09-23", nil, runner)
			if result.Status != "not_observed" || result.Reason != fixture.want {
				t.Fatalf("unexpected result: %+v", result)
			}
		})
	}
}

func TestRegimeShadowRejectsDifferentSummaryAndIndicatorSnapshots(t *testing.T) {
	root := t.TempDir()
	writeShadowSpec(t, root)
	runner := &shadowRunner{results: []toolclient.Result{
		envelope("summary", map[string]any{"product": "TX", "requested_session": "day", "date": "2026-09-22", "session_complete": true, "sessions": map[string]any{"position": map[string]any{"close": 106.0}}}),
		envelope("indicators", map[string]any{"product": "TX", "session": "day", "data_end": "2026-09-22", "latest_close": 106.0, "indicators": map[string]any{"sma120": 100.0, "return60": 0.06, "volatility20": 0.20, "volatility20_p30_252": 0.15, "volatility20_p70_252": 0.30}}),
	}}
	runner.results[1].Envelope.Evidence[0]["sha256"] = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
	result := ObserveRegimeShadow(context.Background(), root, "2026-09-23", nil, runner)
	if result.Status != "not_observed" || result.Reason != "shadow_evidence_digest_failed" {
		t.Fatalf("mismatched snapshots were accepted: %+v", result)
	}
}

func TestCanonicalRegimeShadowSpecIsValid(t *testing.T) {
	root := repositoryRoot(t)
	raw, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(regimeShadowSpecPath)))
	if err != nil {
		t.Fatal(err)
	}
	var spec regimeShadowSpec
	if yaml.Unmarshal(raw, &spec) != nil || !validRegimeShadowSpec(spec) {
		t.Fatal("canonical TMF v2 shadow spec is invalid")
	}
}
