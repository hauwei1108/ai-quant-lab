package main

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/alertstore"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func TestAlertQueuesDeidentifiedIncidentInCanonicalSQLiteAndIsIdempotent(t *testing.T) {
	root := repositoryRoot(t)
	fixtureRoot := temporaryRepositoryFixture(t, root)
	incident, contextPath := writeAlertFixture(t, fixtureRoot, "queue-test", "Gmail API OAuth", true)
	dbPath := filepath.Join(fixtureRoot, "workspace", "runtime", "alert.sqlite3")
	app := NewApp(root)
	app.Now = func() time.Time { return time.Date(2026, 8, 11, 8, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60)) }

	first, firstCode := app.Run(context.Background(), []string{
		"alert", "--incident", incident, "--context", contextPath, "--db", dbPath,
	})
	second, secondCode := app.Run(context.Background(), []string{
		"alert", "--incident", incident, "--context", contextPath, "--db", dbPath,
	})
	if firstCode != 0 || secondCode != 0 {
		t.Fatalf("first=%#v code=%d second=%#v code=%d", first, firstCode, second, secondCode)
	}
	if first.Data["canonical_store"] != "runtime_sqlite" || first.Data["status"] != "pending" {
		t.Fatalf("unexpected first result: %#v", first.Data)
	}
	if second.Data["idempotent_replay"] != true {
		t.Fatalf("expected idempotent replay: %#v", second.Data)
	}
	if first.Data["alert_id"] != second.Data["alert_id"] {
		t.Fatalf("alert id changed: first=%#v second=%#v", first.Data["alert_id"], second.Data["alert_id"])
	}

	store := openAlertStoreForTest(t, dbPath)
	defer store.Close()
	record, err := store.Get(context.Background(), first.Data["alert_id"].(string))
	if err != nil {
		t.Fatal(err)
	}
	if record.Status != alertstore.StatusPending {
		t.Fatalf("record=%+v", record)
	}
	encoded, err := json.Marshal(first)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(encoded), "@") || strings.Contains(string(encoded), "fund.manager@example") {
		t.Fatalf("result exposed recipient data: %s", encoded)
	}
}

func TestAlertReceiptIsReadOnlyAndReportsRuntimeUnknownWithoutRetry(t *testing.T) {
	root := repositoryRoot(t)
	fixtureRoot := temporaryRepositoryFixture(t, root)
	incident, contextPath := writeAlertFixture(t, fixtureRoot, "receipt-test", "Gmail API OAuth", true)
	dbPath := filepath.Join(fixtureRoot, "workspace", "runtime", "alert.sqlite3")
	app := NewApp(root)
	app.Now = func() time.Time { return time.Date(2026, 8, 11, 8, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60)) }
	queued, code := app.Run(context.Background(), []string{
		"alert", "--incident", incident, "--context", contextPath, "--db", dbPath,
	})
	if code != 0 {
		t.Fatalf("queued=%#v code=%d", queued, code)
	}

	store := openAlertStoreForTest(t, dbPath)
	claim, err := store.ClaimDelivery(context.Background(), queued.Data["alert_id"].(string), time.Date(2026, 8, 11, 8, 1, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60)))
	if err != nil {
		store.Close()
		t.Fatal(err)
	}
	_, _, err = store.RecordDelivery(context.Background(), alertstore.DeliveryOutcome{
		AlertID:      claim.AlertID,
		Attempt:      claim.Attempt,
		Status:       alertstore.StatusUnknown,
		FailureClass: "provider_response_timeout",
		OccurredAt:   time.Date(2026, 8, 11, 8, 1, 1, 0, time.FixedZone("Asia/Taipei", 8*60*60)),
	})
	if err != nil {
		store.Close()
		t.Fatal(err)
	}
	if err = store.Close(); err != nil {
		t.Fatal(err)
	}

	result, resultCode := app.Run(context.Background(), []string{
		"alert-receipt", "--alert-id", claim.AlertID, "--db", dbPath,
	})
	if resultCode != 0 || result.Status != "ok" {
		t.Fatalf("result=%#v code=%d", result, resultCode)
	}
	if result.Data["status"] != "unknown" || result.Data["retryable"] != false || result.Data["query_only"] != true {
		t.Fatalf("unexpected receipt data: %#v", result.Data)
	}
	encoded, err := json.Marshal(result)
	if err != nil {
		t.Fatal(err)
	}
	for _, forbidden := range []string{"message-raw", "thread-raw", "fund.manager@example", "refresh-token"} {
		if strings.Contains(string(encoded), forbidden) {
			t.Fatalf("receipt query exposed forbidden value %q: %s", forbidden, encoded)
		}
	}
}

func TestAlertReceiptDoesNotAcceptLegacy人工回執參數(t *testing.T) {
	root := repositoryRoot(t)
	app := NewApp(root)
	result, code := app.Run(context.Background(), []string{
		"alert-receipt", "--outbox", "workspace/notifications/outbox/old.json",
		"--provider", "gmail_api_oauth", "--message-id", "manual-id",
		"--accepted-at", "2026-08-11T08:00:00+08:00",
	})
	if code != 2 || result.Error == nil || result.Error.Code != "invalid_input" {
		t.Fatalf("result=%#v code=%d", result, code)
	}
}

func TestAlertFromUnapprovedDeliveryContextIsStoredButCannotBeClaimed(t *testing.T) {
	root := repositoryRoot(t)
	fixtureRoot := temporaryRepositoryFixture(t, root)
	incident, contextPath := writeAlertFixture(t, fixtureRoot, "not-authorized", "Gmail API OAuth", false)
	dbPath := filepath.Join(fixtureRoot, "workspace", "runtime", "alert.sqlite3")
	app := NewApp(root)
	app.Now = func() time.Time { return time.Date(2026, 8, 11, 8, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60)) }

	queued, code := app.Run(context.Background(), []string{
		"alert", "--incident", incident, "--context", contextPath, "--db", dbPath,
	})
	if code != 0 || queued.Data["status"] != "awaiting_delivery_authorization" {
		t.Fatalf("queued=%#v code=%d", queued, code)
	}
	store := openAlertStoreForTest(t, dbPath)
	defer store.Close()
	if _, err := store.ClaimDelivery(context.Background(), queued.Data["alert_id"].(string), app.Now().Add(time.Minute)); !errors.Is(err, alertstore.ErrNotDispatchable) {
		t.Fatalf("error=%v", err)
	}
}

func repositoryRoot(t *testing.T) string {
	t.Helper()
	working, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	for current := working; ; current = filepath.Dir(current) {
		if _, err = os.Stat(filepath.Join(current, "go.mod")); err == nil {
			return current
		}
		parent := filepath.Dir(current)
		if parent == current {
			t.Fatal("repository root not found")
		}
	}
}

func temporaryRepositoryFixture(t *testing.T, root string) string {
	t.Helper()
	path, err := os.MkdirTemp(filepath.Join(root, "workspace"), ".report-cli-test-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(path) })
	return path
}

func writeAlertFixture(t *testing.T, root, taskID, provider string, connected bool) (string, string) {
	t.Helper()
	evidence := filepath.Join(root, "evidence.json")
	writeTestFile(t, evidence, `{"decision":"rejected"}`+"\n")
	evidenceHash := digestFileForTest(t, evidence)
	contextPath := filepath.Join(root, "context.yaml")
	connectionStatus := "disconnected"
	if connected {
		connectionStatus = "connected_and_verified"
	}
	writeTestFile(t, contextPath, strings.Join([]string{
		"task_id: " + taskID,
		"status: active",
		"notifications:",
		"  preferred_channel: email",
		"  provider: " + provider,
		"  provider_approved: true",
		"  connection_status: " + connectionStatus,
		"  external_delivery_enabled: true",
		"  recipient_alias: fund_manager",
		"  store_recipient_address: false",
		"",
	}, "\n"))
	incidentPath := filepath.Join(root, "incident.yaml")
	writeTestFile(t, incidentPath, strings.Join([]string{
		"alert_schema_version: 1",
		"task_id: " + taskID,
		"occurred_at: 2026-08-11T07:59:00+08:00",
		"severity: critical",
		"category: runtime_failure",
		"summary: Runtime無法完成零交易啟動檢查。",
		"recommended_action: 維持停止並等待人工檢查。",
		"dedup_key: " + taskID + "-dedup",
		"recipient_alias: fund_manager",
		"channel: email",
		"evidence:",
		"  - type: runtime_check",
		"    path: " + evidence,
		"    sha256: " + evidenceHash,
		"",
	}, "\n"))
	return incidentPath, contextPath
}

func writeTestFile(t *testing.T, path, content string) {
	t.Helper()
	if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
		t.Fatal(err)
	}
}

func digestFileForTest(t *testing.T, path string) string {
	t.Helper()
	digest, err := digestPath(path)
	if err != nil {
		t.Fatal(err)
	}
	return digest
}

func openAlertStoreForTest(t *testing.T, path string) *alertstore.Store {
	t.Helper()
	ctx := context.Background()
	ops, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: path})
	if err != nil {
		t.Fatal(err)
	}
	if err = ops.Close(); err != nil {
		t.Fatal(err)
	}
	store, err := alertstore.Open(ctx, path)
	if err != nil {
		t.Fatal(err)
	}
	return store
}

func TestAppDoesNotReturnRawDatabaseErrors(t *testing.T) {
	app := NewApp(repositoryRoot(t))
	result, code := app.Run(context.Background(), []string{
		"alert-receipt", "--alert-id", "missing", "--db", filepath.Join(t.TempDir(), "missing.sqlite3"),
	})
	if code == 0 || result.Error == nil {
		t.Fatalf("result=%#v code=%d", result, code)
	}
	if strings.Contains(result.Error.Message, "missing.sqlite3") {
		t.Fatalf("raw database error leaked: %#v", result.Error)
	}
}
