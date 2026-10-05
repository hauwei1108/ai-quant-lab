package dashboard

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"runtime"
	"strings"
	"testing"
	"time"
)

// Exercise the same all-history routes used by the four tabs, with enough
// retained observations to expose repeated per-date JSON decoding.
func TestHistoricalPagesBoundedWork(t *testing.T) {
	reader := historyLoadFixture(t, 3000, 30)
	for _, endpoint := range []string{"performance", "trades", "strategies", "operations"} {
		t.Run(endpoint, func(t *testing.T) {
			runtime.GC()
			var before, after runtime.MemStats
			runtime.ReadMemStats(&before)
			ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
			defer cancel()
			request := httptest.NewRequest(http.MethodGet, "/history/"+endpoint+"?range=all", nil).WithContext(ctx)
			response := httptest.NewRecorder()
			start := time.Now()
			Handler(reader).ServeHTTP(response, request)
			elapsed := time.Since(start)
			runtime.ReadMemStats(&after)
			allocated := after.TotalAlloc - before.TotalAlloc
			t.Logf("status=%d elapsed=%s allocated=%.1f MiB", response.Code, elapsed, float64(allocated)/(1<<20))
			if response.Code != http.StatusOK || ctx.Err() != nil {
				t.Fatalf("history page exceeded its request budget: status=%d elapsed=%s", response.Code, elapsed)
			}
			if allocated > 192<<20 {
				t.Fatalf("history page repeatedly rebuilt retained observations: allocated %.1f MiB", float64(allocated)/(1<<20))
			}
		})
	}
}

func TestHistoryCancelsProjectionAfterAcquisition(t *testing.T) {
	reader := historyLoadFixture(t, 3000, 30)
	for _, endpoint := range []string{"performance", "trades", "strategies", "operations"} {
		t.Run(endpoint, func(t *testing.T) {
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			// resolveHistoryWindow asks for the clock after SQLite acquisition.
			reader.now = func() time.Time { cancel(); return time.Date(2026, 9, 30, 12, 0, 0, 0, taipei) }
			request := HistoryRequest{Range: HistoryRange1M}
			var err error
			switch endpoint {
			case "performance":
				_, err = reader.HistoricalPerformance(ctx, request)
			case "trades":
				_, err = reader.HistoricalTrades(ctx, request)
			case "strategies":
				_, err = reader.HistoricalStrategies(ctx, request)
			case "operations":
				_, err = reader.HistoricalOperations(ctx, request)
			}
			if !errors.Is(err, context.Canceled) {
				t.Fatalf("canceled projection returned success/partial data: %v", err)
			}
		})
	}
}

func historyLoadFixture(t *testing.T, count, days int) *Reader {
	t.Helper()
	path := newCanonicalRuntimeDB(t)
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	tx, err := db.Begin()
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback()
	statement, err := tx.Prepare("INSERT INTO runtime_events(event_sequence,event_id,event_type,cycle_id,payload_json,previous_event_hash,event_hash,created_at) VALUES(?,?,?,?,?,?,?,?)")
	if err != nil {
		t.Fatal(err)
	}
	defer statement.Close()
	first := time.Date(2026, 9, 1, 9, 0, 0, 0, taipei)
	payload := string(encodeJSONWithoutHTML(map[string]any{"agent_paper_state_schema_version": 1, "state": "agent_waiting_entry", "details": map[string]any{"reason": strings.Repeat("synthetic observation ", 20)}}))
	previous := ""
	for i := 0; i < count; i++ {
		at := first.AddDate(0, 0, i*days/count).Add(time.Duration(i%200) * time.Second)
		event := runtimeEvent{sequence: int64(i + 1), eventID: fmt.Sprintf("load-%d", i), eventType: "paper.agent_session.state", cycleID: "load-" + at.Format(time.DateOnly), payload: payload, createdAt: at, createdRaw: at.Format(time.RFC3339Nano)}
		event.eventHash = eventDigest(event, previous)
		if _, err = statement.Exec(event.sequence, event.eventID, event.eventType, event.cycleID, event.payload, nullableString(previous), event.eventHash, event.createdRaw); err != nil {
			t.Fatal(err)
		}
		previous = event.eventHash
	}
	if err = statement.Close(); err != nil {
		t.Fatal(err)
	}
	if err = tx.Commit(); err != nil {
		t.Fatal(err)
	}
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: path, Now: func() time.Time { return first.AddDate(0, 0, days) }})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { reader.Close() })
	return reader
}
