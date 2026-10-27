package dashboard

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"testing"
	"time"
)

// startReadAPI serves query on a Unix socket in a short temporary directory
// (socket paths are limited to about 100 bytes) and returns its path.
func startReadAPI(t *testing.T, query DashboardReadModel) string {
	t.Helper()
	directory, err := os.MkdirTemp("", "aiql-read-api-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.RemoveAll(directory) })
	socket := filepath.Join(directory, "dashboard.sock")
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() { done <- ServeReadAPI(ctx, socket, NewReadAPI(query)) }()
	t.Cleanup(func() {
		cancel()
		if err := <-done; err != nil {
			t.Error(err)
		}
	})
	deadline := time.Now().Add(5 * time.Second)
	for {
		if info, err := os.Lstat(socket); err == nil && info.Mode()&os.ModeSocket != 0 {
			if info.Mode().Perm() != 0o660 {
				t.Fatalf("socket mode=%v", info.Mode().Perm())
			}
			return socket
		}
		if time.Now().After(deadline) {
			t.Fatal("read API socket did not appear")
		}
		time.Sleep(10 * time.Millisecond)
	}
}

func serveOnce(handler http.Handler, method, target string) *httptest.ResponseRecorder {
	recorder := httptest.NewRecorder()
	handler.ServeHTTP(recorder, httptest.NewRequest(method, target, nil))
	return recorder
}

func decodedBody(t *testing.T, raw []byte) any {
	t.Helper()
	var value any
	if err := json.Unmarshal(raw, &value); err != nil {
		t.Fatalf("body is not JSON: %v %s", err, raw)
	}
	return value
}

// Every route answers the same through the owner's socket as from a Reader in
// the same process: status code and JSON body.
func TestRemoteReadAPIMatchesTheInProcessHandler(t *testing.T) {
	store := historyEquivalenceStore(t, "ledger")
	reader := openEquivalenceReader(t, store, true)
	remote, err := NewRemoteReadAPI(startReadAPI(t, reader), ModePaper, "")
	if err != nil {
		t.Fatal(err)
	}
	local := Handler(reader)
	for _, target := range []string{
		"/history/performance?range=all",
		"/history/trades?range=all",
		"/history/strategies?range=all",
		"/history/day?trading_date=2026-09-22",
		"/history/day?trading_date=bad",
		"/portfolio/positions",
		"/portfolio/equity?range=all",
		"/status",
		"/logs?limit=20",
		"/logs?unknown=1",
		"/paper/session?trading_date=2026-09-22&session=day",
		"/missing",
	} {
		want := serveOnce(local, http.MethodGet, target)
		got := serveOnce(remote, http.MethodGet, target)
		if got.Code != want.Code || !reflect.DeepEqual(decodedBody(t, got.Body.Bytes()), decodedBody(t, want.Body.Bytes())) {
			t.Fatalf("%s: remote %d %s, local %d %s", target, got.Code, got.Body.Bytes(), want.Code, want.Body.Bytes())
		}
		if got.Header().Get("Cache-Control") != "no-store" || got.Header().Get("Content-Type") != "application/json; charset=utf-8" {
			t.Fatalf("%s: headers %v", target, got.Header())
		}
	}
	if !remote.DataSourceAvailable(context.Background()) {
		t.Fatal("owner store reported unavailable")
	}
}

func TestRemoteReadAPIFailsClosedWithoutTheOwner(t *testing.T) {
	remote, err := NewRemoteReadAPI(filepath.Join(t.TempDir(), "absent.sock"), ModePaper, "")
	if err != nil {
		t.Fatal(err)
	}
	got := serveOnce(remote, http.MethodGet, "/status")
	if got.Code != http.StatusServiceUnavailable || decodedBody(t, got.Body.Bytes()).(map[string]any)["error"] != "dashboard_unavailable" {
		t.Fatalf("absent owner: %d %s", got.Code, got.Body.Bytes())
	}
	if remote.DataSourceAvailable(context.Background()) {
		t.Fatal("absent owner reported available")
	}
	if _, err = NewRemoteReadAPI("", ModePaper, ""); err == nil {
		t.Fatal("empty socket path accepted")
	}
}

func TestReadAPIIsGetOnlyAndReportsItsStore(t *testing.T) {
	socket := startReadAPI(t, &fakeQuery{})
	remote, err := NewRemoteReadAPI(socket, ModePaper, "")
	if err != nil {
		t.Fatal(err)
	}
	for _, handler := range []http.Handler{NewReadAPI(&fakeQuery{}), remote} {
		if got := serveOnce(handler, http.MethodPost, "/status"); got.Code != http.StatusMethodNotAllowed {
			t.Fatalf("POST status=%d", got.Code)
		}
	}
	// The owner's health is not an API route on the Dashboard side.
	if got := serveOnce(remote, http.MethodGet, "/healthz"); got.Code != http.StatusNotFound {
		t.Fatalf("forwarded health=%d", got.Code)
	}
	// fakeQuery has no DataSourceStatus, so the owner reports its store as readable.
	if !remote.DataSourceAvailable(context.Background()) {
		t.Fatal("owner health not read")
	}
	unavailable := startReadAPI(t, closedSource{&fakeQuery{}})
	remote, err = NewRemoteReadAPI(unavailable, ModePaper, "")
	if err != nil {
		t.Fatal(err)
	}
	if remote.DataSourceAvailable(context.Background()) {
		t.Fatal("closed owner store reported available")
	}
}

type closedSource struct{ *fakeQuery }

func (closedSource) DataSourceAvailable(context.Context) bool { return false }

// The owner never reads Development research; the Dashboard adds it to the
// strategies response from its own read-only mount.
func TestRemoteReadAPIAddsResearchFromTheDashboardMount(t *testing.T) {
	path := filepath.Join(t.TempDir(), "research.sqlite3")
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = db.Exec("CREATE TABLE research_trials (run_id TEXT,created_at TEXT,payload TEXT,sha256 TEXT)"); err != nil {
		t.Fatal(err)
	}
	payload := `{"run_id":"trial-1","created_at":"2026-09-08T01:00:00Z","strategy_id":"example","strategy_version":"0.1.0","sample":{"start":"2025-01-01","end":"2025-12-31"},"net_pnl_points":20,"authority_effect":"none"}`
	digest := sha256.Sum256([]byte(payload))
	if _, err = db.Exec("INSERT INTO research_trials VALUES (?,?,?,?)", "trial-1", "2026-09-08", payload, hex.EncodeToString(digest[:])); err != nil {
		t.Fatal(err)
	}
	db.Close()
	store := historyEquivalenceStore(t, "ledger")
	reader := openEquivalenceReader(t, store, true)
	remote, err := NewRemoteReadAPI(startReadAPI(t, reader), ModePaper, path)
	if err != nil {
		t.Fatal(err)
	}
	got := serveOnce(remote, http.MethodGet, "/history/strategies?range=all")
	var value struct {
		Research   ResearchView    `json:"research"`
		Strategies json.RawMessage `json:"strategies"`
	}
	if got.Code != http.StatusOK || json.Unmarshal(got.Body.Bytes(), &value) != nil || value.Research.Status != "available" || len(value.Research.Trials) != 1 || len(value.Strategies) == 0 {
		t.Fatalf("strategies with research: %d %s", got.Code, got.Body.Bytes())
	}
}
