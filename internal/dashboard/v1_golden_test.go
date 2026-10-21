package dashboard

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"testing"
)

// The v1 golden responses pin the routes whose meaning contract v2 keeps:
// the daily views with explicit dates, the Operations events and totals, and
// the history bounds. They were captured from the v1 code on the equivalence
// fixture (written through the production ledger writer) with
// AIQL_DASHBOARD_UPDATE_V1_GOLDEN=1; v2 must return the same bodies after
// dropping schema_version and integrity. Two v2 changes are normalized out:
// a Portfolio entry trade now takes its side, direction, contract and
// quantity from the ledger lot (v1 read the fill's empty Risk copy), and the
// Operations meta follows the v2 day rules (only events and totals are kept).
// One v1 guess is corrected in the expected body (v1GoldenCorrections).

const v1GoldenDir = "testdata/v1-golden"

var v1GoldenDates = []string{"2026-09-14", "2026-09-15", "2026-09-16", "2026-09-17", "2026-09-18", "2026-09-19", "2026-09-21", "2026-09-22", "2026-09-23"}

func v1GoldenTargets() []string {
	targets := []string{"/history/bounds"}
	for _, query := range []string{"range=all", "range=7d", "range=custom&from=2026-09-12&to=2026-09-30", "range=all&limit=5&offset=3"} {
		targets = append(targets, "/history/operations?"+query)
	}
	for _, date := range v1GoldenDates {
		for _, route := range []string{"today", "position", "timeline", "system-status", "trades"} {
			targets = append(targets, "/"+route+"?trading_date="+date)
		}
	}
	return targets
}

func TestRoutesMatchV1Golden(t *testing.T) {
	update := os.Getenv("AIQL_DASHBOARD_UPDATE_V1_GOLDEN") == "1"
	for _, variant := range []string{"full", "no_ledger"} {
		t.Run(variant, func(t *testing.T) {
			reader := openEquivalenceReader(t, historyEquivalenceStore(t, variant), true)
			handler := Handler(reader)
			got := map[string]any{}
			for _, target := range v1GoldenTargets() {
				var value any
				if err := json.Unmarshal(serveEquivalence(t, handler, target), &value); err != nil {
					t.Fatal(err)
				}
				got[target] = normalizeV1Golden(target, value)
			}
			path := filepath.Join(v1GoldenDir, variant+".json")
			if update {
				var buffer bytes.Buffer
				encoder := json.NewEncoder(&buffer)
				encoder.SetIndent("", "  ")
				encoder.SetEscapeHTML(false)
				if err := encoder.Encode(got); err != nil {
					t.Fatal(err)
				}
				if err := os.MkdirAll(v1GoldenDir, 0o755); err != nil {
					t.Fatal(err)
				}
				if err := os.WriteFile(path, buffer.Bytes(), 0o644); err != nil {
					t.Fatal(err)
				}
				return
			}
			raw, err := os.ReadFile(path)
			if err != nil {
				t.Fatal(err)
			}
			var want map[string]any
			if err = json.Unmarshal(raw, &want); err != nil {
				t.Fatal(err)
			}
			keys := make([]string, 0, len(want))
			for key := range want {
				keys = append(keys, key)
			}
			sort.Strings(keys)
			if len(keys) != len(got) {
				t.Fatalf("golden has %d targets, served %d", len(keys), len(got))
			}
			for _, target := range keys {
				v1GoldenCorrections(variant, target, want[target])
				if !reflect.DeepEqual(want[target], got[target]) {
					wantJSON, _ := json.Marshal(want[target])
					gotJSON, _ := json.Marshal(got[target])
					t.Fatalf("%s differs from the v1 golden\nwant %s\n got %s", target, wantJSON, gotJSON)
				}
			}
		})
	}
}

// normalizeV1Golden drops what v2 adds or deliberately changes (see above).
func normalizeV1Golden(target string, value any) any {
	value = dropKeys(value, "schema_version", "integrity")
	object, ok := value.(map[string]any)
	if !ok {
		return value
	}
	if len(target) >= len("/history/operations") && target[:len("/history/operations")] == "/history/operations" {
		return map[string]any{"events": object["events"], "total_records": object["total_records"]}
	}
	if len(target) >= len("/trades") && target[:len("/trades")] == "/trades" {
		if trades, ok := object["trades"].([]any); ok {
			for _, trade := range trades {
				// Portfolio entry trades carry the entry client order id.
				if row, ok := trade.(map[string]any); ok && row["effect"] == "entry" && strings.Contains(fmt.Sprint(row["id"]), "-entry-") {
					for _, key := range []string{"side", "direction", "contract", "quantity"} {
						delete(row, key)
					}
				}
			}
		}
	}
	return object
}

// v1GoldenCorrections applies to a v1 golden body the one deliberate v2
// change of meaning: on 2026-09-22 the full fixture holds a multi-day lot whose
// last snapshot is 10:00 and is read at 14:30. v1 showed that snapshot as the
// last session mark; v2 (mark_status.go closedSessionMark) calls it stale,
// because the polls up to the close are missing, so the day's P&L observation
// is unavailable and its system status a warning.
func v1GoldenCorrections(variant, target string, want any) {
	if variant != "full" || target != "/system-status?trading_date=2026-09-22" && target != "/today?trading_date=2026-09-22" {
		return
	}
	status, _ := want.(map[string]any)
	if nested, ok := status["system_status"].(map[string]any); ok {
		status = nested
	}
	if status == nil {
		return
	}
	status["status"] = "warning"
	status["reasons"] = []any{"pnl_observation_unavailable"}
}

func dropKeys(value any, keys ...string) any {
	switch typed := value.(type) {
	case map[string]any:
		for _, key := range keys {
			delete(typed, key)
		}
		for key, child := range typed {
			typed[key] = dropKeys(child, keys...)
		}
		return typed
	case []any:
		for index, child := range typed {
			typed[index] = dropKeys(child, keys...)
		}
		return typed
	}
	return value
}
