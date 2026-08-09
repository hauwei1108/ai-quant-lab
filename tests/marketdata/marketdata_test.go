package marketdata_test

import (
	"context"
	"errors"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/contract"
	"github.com/hauwei1108/ai-quant-lab/internal/marketdata"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

type fakeRunner struct {
	result toolclient.Result
	err    error
	tool   toolclient.Tool
	args   []string
}

func (r *fakeRunner) Run(_ context.Context, tool toolclient.Tool, args ...string) (toolclient.Result, error) {
	r.tool = tool
	r.args = append([]string(nil), args...)
	return r.result, r.err
}

func TestProductionAdapterStatusParsesAndCopiesManifestEvidence(t *testing.T) {
	runner := &fakeRunner{result: toolclient.Result{
		ExitCode: 0,
		Envelope: contract.Envelope{
			SchemaVersion: "1", Tool: "market", Command: "data status", Status: "ok",
			Data: map[string]any{
				"product": "TX", "partition_count": 1, "record_count": 12,
				"data_start": "2026-01-01", "data_end": "2026-01-02", "days_old": 3,
				"sources": []any{"finmind"}, "sessions": []any{"position"},
			},
			Evidence: []map[string]any{{"type": "manifest", "path": "snapshot.manifest.json"}},
		},
	}}
	data, err := marketdata.NewProductionAdapter(runner)
	if err != nil {
		t.Fatal(err)
	}
	got, err := data.Status(context.Background(), marketdata.ProductTX)
	if err != nil {
		t.Fatal(err)
	}
	if runner.tool != toolclient.Market || len(runner.args) != 4 || runner.args[0] != "data" || runner.args[1] != "status" || runner.args[2] != "--product" || runner.args[3] != "TX" {
		t.Fatalf("unexpected runner call: %q %v", runner.tool, runner.args)
	}
	if got.Product != marketdata.ProductTX || got.PartitionCount != 1 || len(got.ManifestEvidence) != 1 {
		t.Fatalf("unexpected status: %#v", got)
	}
	got.Sources[0] = "mutated"
	got.ManifestEvidence[0].Path = "mutated"
	again, err := data.Status(context.Background(), marketdata.ProductTX)
	if err != nil {
		t.Fatal(err)
	}
	if again.Sources[0] != "finmind" || again.ManifestEvidence[0].Path != "snapshot.manifest.json" {
		t.Fatal("status result retained mutable state")
	}
}

func TestProductionAdapterSummaryRequiresCompleteTaipeiEvidence(t *testing.T) {
	runner := &fakeRunner{result: toolclient.Result{
		ExitCode: 0,
		Envelope: contract.Envelope{
			SchemaVersion: "1", Tool: "market", Command: "summary", Status: "ok",
			Data: map[string]any{
				"product": "TMF", "date": "2026-01-02", "requested_session": "night",
				"source_latest_date": "2026-01-02", "latest_incomplete_session_skipped": false,
				"session_complete": true, "session_completed_at": "2026-01-03T05:00:00+08:00",
				"timezone": "Asia/Taipei", "front_contract": "202602",
				"front_contract_selection": "volume", "operational_session_evidence_used": false,
				"sessions": map[string]any{"after_market": map[string]any{
					"open": 100.0, "high": 110.0, "low": 90.0, "close": 105.0,
					"volume": 10, "settlement_price": 104.0, "open_interest": 20,
				}},
			},
			Evidence: []map[string]any{{"type": "dataset", "path": "data.jsonl", "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}},
		},
	}}
	data, err := marketdata.NewProductionAdapter(runner)
	if err != nil {
		t.Fatal(err)
	}
	got, err := data.Summary(context.Background(), marketdata.ProductTMF, marketdata.SessionNight)
	if err != nil {
		t.Fatal(err)
	}
	if got.Product != marketdata.ProductTMF || got.RequestedSession != marketdata.SessionNight || !got.SessionComplete {
		t.Fatalf("unexpected summary: %#v", got)
	}
	if got.Sessions["after_market"].High != 110 || got.Sessions["after_market"].OpenInterest != 20 {
		t.Fatalf("unexpected aggregate: %#v", got.Sessions)
	}
	got.Sessions["after_market"] = marketdata.SessionAggregate{}
	again, err := data.Summary(context.Background(), marketdata.ProductTMF, marketdata.SessionNight)
	if err != nil {
		t.Fatal(err)
	}
	if again.Sessions["after_market"].High != 110 {
		t.Fatal("summary result retained mutable state")
	}
}

func TestProductionAdapterFailsClosedForInvalidStatus(t *testing.T) {
	cases := []struct {
		name     string
		data     map[string]any
		evidence []map[string]any
	}{
		{"wrong_product", map[string]any{"product": "TX", "partition_count": 1, "record_count": 1, "data_start": "2026-01-01", "data_end": "2026-01-01", "days_old": 0, "sources": []any{"finmind"}, "sessions": []any{"position"}}, []map[string]any{{"type": "manifest", "path": "x"}}},
		{"manifest_mismatch", map[string]any{"product": "TMF", "partition_count": 2, "record_count": 1, "data_start": "2026-01-01", "data_end": "2026-01-01", "days_old": 0, "sources": []any{"finmind"}, "sessions": []any{"position"}}, []map[string]any{{"type": "manifest", "path": "x"}}},
		{"negative_count", map[string]any{"product": "TX", "partition_count": -1, "record_count": 1, "data_start": "2026-01-01", "data_end": "2026-01-01", "days_old": 0, "sources": []any{"finmind"}, "sessions": []any{"position"}}, []map[string]any{{"type": "manifest", "path": "x"}}},
		{"reversed_dates", map[string]any{"product": "TX", "partition_count": 1, "record_count": 1, "data_start": "2026-01-03", "data_end": "2026-01-02", "days_old": 0, "sources": []any{"finmind"}, "sessions": []any{"position"}}, []map[string]any{{"type": "manifest", "path": "x"}}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			runner := &fakeRunner{result: toolclient.Result{ExitCode: 0, Envelope: contract.Envelope{SchemaVersion: "1", Tool: "market", Command: "data status", Status: "ok", Data: tc.data, Evidence: tc.evidence}}}
			data, err := marketdata.NewProductionAdapter(runner)
			if err != nil {
				t.Fatal(err)
			}
			if _, err := data.Status(context.Background(), marketdata.ProductTMF); err == nil {
				t.Fatal("expected fail closed")
			}
		})
	}
}

func TestProductionAdapterRejectsNonNilEnvelopeError(t *testing.T) {
	for _, command := range []string{"data status", "summary"} {
		runner := &fakeRunner{result: toolclient.Result{ExitCode: 0, Envelope: contract.Envelope{SchemaVersion: "1", Tool: "market", Command: command, Status: "ok", Error: map[string]any{"code": "warning"}}}}
		data, err := marketdata.NewProductionAdapter(runner)
		if err != nil {
			t.Fatal(err)
		}
		if command == "data status" {
			if _, err := data.Status(context.Background(), marketdata.ProductTX); err == nil {
				t.Fatal("expected status envelope error rejection")
			}
		} else {
			if _, err := data.Summary(context.Background(), marketdata.ProductTX, marketdata.SessionDay); err == nil {
				t.Fatal("expected summary envelope error rejection")
			}
		}
	}
}

func TestProductionAdapterRejectsEmptySummaryCollectionsAndMalformedEvidence(t *testing.T) {
	base := map[string]any{
		"product": "TX", "date": "2026-01-02", "requested_session": "day", "source_latest_date": "2026-01-02",
		"latest_incomplete_session_skipped": false, "session_complete": true, "session_completed_at": "2026-01-02T13:45:00+08:00",
		"timezone": "Asia/Taipei", "front_contract": "202602", "front_contract_selection": "volume", "operational_session_evidence_used": false,
		"sessions": map[string]any{"position": map[string]any{"open": 100.0, "high": 110.0, "low": 90.0, "close": 105.0, "volume": 10, "settlement_price": 104.0, "open_interest": 20}},
	}
	for _, tc := range []struct {
		name     string
		sessions map[string]any
		evidence []map[string]any
	}{
		{"empty_sessions", map[string]any{}, []map[string]any{{"type": "dataset", "path": "x", "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}}},
		{"empty_evidence", base["sessions"].(map[string]any), []map[string]any{}},
		{"malformed_evidence_type", base["sessions"].(map[string]any), []map[string]any{{"path": "x", "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}}},
		{"malformed_evidence_path", base["sessions"].(map[string]any), []map[string]any{{"type": "dataset", "path": 7, "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}}},
		{"malformed_evidence_sha", base["sessions"].(map[string]any), []map[string]any{{"type": "dataset", "path": "x", "sha256": "invalid"}}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			data := make(map[string]any, len(base))
			for key, value := range base {
				data[key] = value
			}
			data["sessions"] = tc.sessions
			runner := &fakeRunner{result: toolclient.Result{ExitCode: 0, Envelope: contract.Envelope{SchemaVersion: "1", Tool: "market", Command: "summary", Status: "ok", Data: data, Evidence: tc.evidence}}}
			adapter, err := marketdata.NewProductionAdapter(runner)
			if err != nil {
				t.Fatal(err)
			}
			if _, err := adapter.Summary(context.Background(), marketdata.ProductTX, marketdata.SessionDay); err == nil {
				t.Fatal("expected fail closed")
			}
		})
	}
}

func TestProductionAdapterFailsClosedForIncompleteSummaryAndRunnerFailure(t *testing.T) {
	runner := &fakeRunner{err: errors.New("runner failed")}
	data, err := marketdata.NewProductionAdapter(runner)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := data.Summary(context.Background(), marketdata.ProductTX, marketdata.SessionAll); err == nil {
		t.Fatal("expected runner failure")
	}

	runner.err = nil
	runner.result = toolclient.Result{ExitCode: 0, Envelope: contract.Envelope{SchemaVersion: "1", Tool: "market", Command: "summary", Status: "ok", Data: map[string]any{
		"product": "TX", "date": "2026-01-02", "requested_session": "all", "source_latest_date": "2026-01-02",
		"latest_incomplete_session_skipped": false, "session_complete": false, "session_completed_at": "2026-01-02T13:45:00+08:00",
		"timezone": "Asia/Taipei", "front_contract": "202602", "front_contract_selection": "volume", "sessions": map[string]any{}, "operational_session_evidence_used": false,
	}, Evidence: []map[string]any{{"type": "dataset", "path": "x", "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}}}}
	if _, err := data.Summary(context.Background(), marketdata.ProductTX, marketdata.SessionAll); err == nil {
		t.Fatal("expected incomplete summary rejection")
	}
}

func TestProductionAdapterSummarySessionShapeAndCompletionDate(t *testing.T) {
	aggregate := func() map[string]any {
		return map[string]any{"open": 100.0, "high": 110.0, "low": 90.0, "close": 105.0, "volume": 10, "settlement_price": 104.0, "open_interest": 20}
	}
	cloneSessions := func(names ...string) map[string]any {
		result := make(map[string]any, len(names))
		for _, name := range names {
			result[name] = aggregate()
		}
		return result
	}
	validEvidence := []map[string]any{{"type": "dataset", "path": "data.jsonl", "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}}
	tests := []struct {
		name        string
		requested   marketdata.Session
		sessions    map[string]any
		completedAt string
		wantErr     bool
	}{
		{name: "day_success", requested: marketdata.SessionDay, sessions: cloneSessions("position"), completedAt: "2026-01-02T13:45:00+08:00"},
		{name: "night_success", requested: marketdata.SessionNight, sessions: cloneSessions("after_market"), completedAt: "2026-01-03T05:00:00+08:00"},
		{name: "all_success", requested: marketdata.SessionAll, sessions: cloneSessions("position", "after_market"), completedAt: "2026-01-03T05:00:00+08:00"},
		{name: "day_missing_position", requested: marketdata.SessionDay, sessions: cloneSessions("after_market"), completedAt: "2026-01-02T13:45:00+08:00", wantErr: true},
		{name: "night_missing_after_market", requested: marketdata.SessionNight, sessions: cloneSessions("position"), completedAt: "2026-01-03T05:00:00+08:00", wantErr: true},
		{name: "all_missing_after_market", requested: marketdata.SessionAll, sessions: cloneSessions("position"), completedAt: "2026-01-03T05:00:00+08:00", wantErr: true},
		{name: "day_wrong_key", requested: marketdata.SessionDay, sessions: cloneSessions("after_market", "position"), completedAt: "2026-01-02T13:45:00+08:00", wantErr: true},
		{name: "night_wrong_key", requested: marketdata.SessionNight, sessions: cloneSessions("position", "after_market"), completedAt: "2026-01-03T05:00:00+08:00", wantErr: true},
		{name: "all_unexpected_key", requested: marketdata.SessionAll, sessions: cloneSessions("position", "after_market", "unexpected"), completedAt: "2026-01-03T05:00:00+08:00", wantErr: true},
		{name: "day_wrong_completion_date", requested: marketdata.SessionDay, sessions: cloneSessions("position"), completedAt: "2026-01-03T05:00:00+08:00", wantErr: true},
		{name: "night_wrong_completion_date", requested: marketdata.SessionNight, sessions: cloneSessions("after_market"), completedAt: "2026-01-02T13:45:00+08:00", wantErr: true},
		{name: "all_wrong_completion_date", requested: marketdata.SessionAll, sessions: cloneSessions("position", "after_market"), completedAt: "2026-01-02T13:45:00+08:00", wantErr: true},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			runner := &fakeRunner{result: toolclient.Result{ExitCode: 0, Envelope: contract.Envelope{
				SchemaVersion: "1", Tool: "market", Command: "summary", Status: "ok",
				Data: map[string]any{
					"product": "TX", "date": "2026-01-02", "requested_session": string(test.requested),
					"source_latest_date": "2026-01-02", "latest_incomplete_session_skipped": false,
					"session_complete": true, "session_completed_at": test.completedAt,
					"timezone": "Asia/Taipei", "front_contract": "202602", "front_contract_selection": "volume",
					"sessions": test.sessions, "operational_session_evidence_used": false,
				}, Evidence: validEvidence,
			}}}
			adapter, err := marketdata.NewProductionAdapter(runner)
			if err != nil {
				t.Fatal(err)
			}
			_, err = adapter.Summary(context.Background(), marketdata.ProductTX, test.requested)
			if (err != nil) != test.wantErr {
				t.Fatalf("error = %v, wantErr = %v", err, test.wantErr)
			}
		})
	}
}
