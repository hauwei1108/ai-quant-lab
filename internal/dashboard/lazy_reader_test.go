package dashboard

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// Issue #102: with Paper stopped the store can be unreadable at start. The
// Dashboard must stay up, report it, and open the store once it is readable.
func TestLazyReaderServesUnavailableThenOpensWhenTheStoreAppears(t *testing.T) {
	canonical := newCanonicalRuntimeDB(t)
	path := filepath.Join(t.TempDir(), "runtime.sqlite3")
	clock := fixedNow()
	var log bytes.Buffer
	reader, err := NewLazyReader(Config{Mode: ModePaper, RuntimeDBPath: path, Now: func() time.Time { return clock }}, 15*time.Second, &log)
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()

	if _, err = reader.Today(context.Background(), "2026-08-26"); !errors.Is(err, ErrDatabaseUnavailable) {
		t.Fatalf("err=%v, want ErrDatabaseUnavailable", err)
	}
	if _, err = os.Stat(path); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("lazy reader created the missing database: %v", err)
	}
	if got := strings.Count(log.String(), "dashboard data source is unavailable"); got != 1 {
		t.Fatalf("unavailable logged %d times, want 1: %q", got, log.String())
	}

	raw, err := os.ReadFile(canonical)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(path, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	// Within the retry interval the store is not reopened, so a down store is not hammered.
	if reader.DataSourceAvailable(context.Background()) {
		t.Fatal("reader retried before the retry interval elapsed")
	}
	if got := strings.Count(log.String(), "dashboard data source is unavailable"); got != 1 {
		t.Fatalf("retry inside the interval was attempted: %q", log.String())
	}
	clock = clock.Add(15 * time.Second)
	if !reader.DataSourceAvailable(context.Background()) {
		t.Fatalf("store did not open after the retry interval: %q", log.String())
	}
	if _, err = reader.Today(context.Background(), "2026-08-26"); err != nil {
		t.Fatalf("today after open: %v", err)
	}
}

func TestLazyReaderStillRejectsAnInvalidConfigurationAtStart(t *testing.T) {
	for name, config := range map[string]Config{
		"no mode":  {RuntimeDBPath: "/var/lib/aiql/runtime.sqlite3"},
		"no store": {Mode: ModePaper},
	} {
		if _, err := NewLazyReader(config, time.Second, nil); !errors.Is(err, ErrInvalidConfig) {
			t.Fatalf("%s: err=%v, want ErrInvalidConfig", name, err)
		}
	}
	if _, err := NewLazyReader(Config{Mode: ModePaper, RuntimeDBPath: "/x"}, 0, nil); !errors.Is(err, ErrInvalidConfig) {
		t.Fatalf("zero retry accepted: %v", err)
	}
}

func TestHealthReportsDataSourceAndConfigurationWithoutFailing(t *testing.T) {
	missing, err := NewLazyReader(Config{Mode: ModePaper, RuntimeDBPath: filepath.Join(t.TempDir(), "runtime.sqlite3")}, time.Minute, nil)
	if err != nil {
		t.Fatal(err)
	}
	config := testAppConfig(ModePaper, "http://paper.example.test")
	config.Configuration = ConfigurationUnavailable
	app, err := NewApp(missing, config)
	if err != nil {
		t.Fatal(err)
	}
	recorder := httptest.NewRecorder()
	app.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, "/healthz", nil))
	var health map[string]any
	if err = json.Unmarshal(recorder.Body.Bytes(), &health); err != nil {
		t.Fatal(err)
	}
	// status stays ok so the release health wait does not depend on Paper.
	if recorder.Code != http.StatusOK || health["status"] != "ok" || health["mode"] != "paper" || health["read_only"] != true ||
		health["data_source"] != "unavailable" || health["configuration"] != "unavailable" {
		t.Fatalf("health=%d %s", recorder.Code, recorder.Body.String())
	}

	open, err := NewApp(&fakeQuery{}, testAppConfig(ModePaper, "http://paper.example.test"))
	if err != nil {
		t.Fatal(err)
	}
	recorder = httptest.NewRecorder()
	open.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, "/healthz", nil))
	if !strings.Contains(recorder.Body.String(), `"data_source":"available"`) || !strings.Contains(recorder.Body.String(), `"configuration":"available"`) {
		t.Fatalf("health=%s", recorder.Body.String())
	}

	invalid := testAppConfig(ModePaper, "http://paper.example.test")
	invalid.Configuration = "partial"
	if _, err = NewApp(&fakeQuery{}, invalid); !errors.Is(err, ErrInvalidConfig) {
		t.Fatalf("unknown configuration status accepted: %v", err)
	}
}

func TestLazyReaderReportsAStoreThatStopsBeingReadableAndReopensIt(t *testing.T) {
	path := newCanonicalRuntimeDB(t)
	clock := fixedNow()
	reader, err := NewLazyReader(Config{Mode: ModePaper, RuntimeDBPath: path, Now: func() time.Time { return clock }}, 15*time.Second, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	if !reader.DataSourceAvailable(context.Background()) {
		t.Fatal("store did not open")
	}
	// Simulate a connection that can no longer read the store.
	_ = reader.reader.db.Close()
	if reader.DataSourceAvailable(context.Background()) {
		t.Fatal("an unreadable store was reported available")
	}
	if reader.reader != nil {
		t.Fatal("the unreadable store was kept")
	}
	clock = clock.Add(15 * time.Second)
	if !reader.DataSourceAvailable(context.Background()) {
		t.Fatal("store was not reopened after the retry interval")
	}
}

func TestStrategiesAreUnavailableWithoutPaperConfiguration(t *testing.T) {
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: newCanonicalRuntimeDB(t), ConfigurationUnavailable: true})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	if _, err = reader.HistoricalStrategies(context.Background(), HistoryRequest{Range: HistoryRangeAll}); !errors.Is(err, ErrDatabaseUnavailable) {
		t.Fatalf("err=%v, want ErrDatabaseUnavailable", err)
	}
}

// A Reader reopened after a store failure must queue behind requests still
// running on the previous Reader, or two full Evidence copies are held at once.
func TestLazyReaderReopenKeepsTheEvidenceSlot(t *testing.T) {
	lazy, err := NewLazyReader(Config{Mode: ModePaper, RuntimeDBPath: newCanonicalRuntimeDB(t), Now: fixedNow}, 15*time.Second, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer lazy.Close()
	first, err := lazy.current(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	release, err := first.acquireEvidence(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	defer release()
	lazy.mu.Lock()
	lazy.reader = nil // as DataSourceAvailable does after a failed schema read
	lazy.mu.Unlock()
	defer first.Close()
	second, err := lazy.current(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if second == first {
		t.Fatal("the store was not reopened")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
	defer cancel()
	if _, err = second.acquireEvidence(ctx); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("the reopened Reader did not wait for the previous Reader's request: %v", err)
	}
}
