package diagnosticpaper

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestCurrentContractSkipsExpiredDeliveryMonths(t *testing.T) {
	now := time.Date(2026, 8, 13, 8, 45, 0, 0, taipei())
	rows := []any{
		map[string]any{"code": "TMFG6", "delivery_month": "202607"},
		map[string]any{"code": "TMFI6", "delivery_month": "202609"},
		map[string]any{"code": "TMFH6", "delivery_month": "202608"},
	}
	contract, ok := currentContract(rows, now)
	if !ok || contract["code"] != "TMFH6" {
		t.Fatalf("contract=%v ok=%v", contract, ok)
	}
}

func TestExpiredUnusedAuthorizationCanRefreshButSubmittedOrderCannot(t *testing.T) {
	directory := t.TempDir()
	path := filepath.Join(directory, "authorization.json")
	requestPath := filepath.Join(directory, "execution", "request.json")
	now := time.Date(2026, 8, 13, 9, 0, 0, 0, taipei())
	old := testAuthorization(now.Add(-20*time.Minute), now.Add(-5*time.Minute))
	if err := writeImmutableOrEqual(path, old); err != nil {
		t.Fatal(err)
	}
	fresh := testAuthorization(now, now.Add(15*time.Minute))
	if err := writeRefreshableAuthorization(path, requestPath, fresh, now); err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var stored map[string]any
	if json.Unmarshal(raw, &stored) != nil || stored["issued_at"] != now.Format(time.RFC3339Nano) {
		t.Fatalf("authorization was not refreshed: %s", raw)
	}
	if err = os.MkdirAll(filepath.Dir(requestPath), 0o700); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(requestPath, []byte("{}\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	later := now.Add(20 * time.Minute)
	if err = writeRefreshableAuthorization(path, requestPath, testAuthorization(later, later.Add(15*time.Minute)), later); !errors.Is(err, ErrBrokerStateUnknown) {
		t.Fatalf("err=%v, want broker state unknown", err)
	}
}

func testAuthorization(issuedAt, expiresAt time.Time) map[string]any {
	return map[string]any{
		"schema_version": 1, "authorization_id": "go-risk-test", "source_tool": "risk", "authorized": true, "overridable": false,
		"issued_at": issuedAt.Format(time.RFC3339Nano), "expires_at": expiresAt.Format(time.RFC3339Nano), "task_id": "diagnostic-paper-20260813", "mode": "simulation",
		"order": map[string]any{"product": "TMF", "contract": "TMFR1", "action": "Buy", "position_effect": "Open", "quantity": 1, "price_type": "MKT", "price": 0, "time_in_force": "IOC", "estimated_margin": 31800},
		"risk":  map[string]any{"reason_code": "approved", "state": "normal"},
	}
}
