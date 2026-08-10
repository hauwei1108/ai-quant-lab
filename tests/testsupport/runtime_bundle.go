package testsupport

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

type RuntimeBundle struct {
	Config   string
	Contract string
	Calendar string
	Registry string
}

// WriteRuntimeBundle creates a self-contained, non-operational schedule fixture.
// It deliberately lives outside config/ and workspace/ so tests cannot make a
// retired release look active.
func WriteRuntimeBundle(t testing.TB, root string) RuntimeBundle {
	t.Helper()
	if err := os.MkdirAll(root, 0o700); err != nil {
		t.Fatal(err)
	}
	write := func(name string, content []byte) string {
		t.Helper()
		path := filepath.Join(root, name)
		if err := os.WriteFile(path, content, 0o600); err != nil {
			t.Fatal(err)
		}
		return path
	}
	contract := []byte("fixture: non-operational\n")
	calendar := []byte(`{"calendar_id":"taifex-futures-market-calendar","version":"test","year":2026,"market":"TAIFEX","known_through":"2026-12-31","scheduled_non_trading_dates":[],"extraordinary_non_trading_dates":[],"sources":[],"runtime_policy":{"weekends_are_non_trading":true,"future_scheduled_dates_are_verified_as_of_known_through":true,"emergency_closure_monitoring_still_required":true,"unknown_year_effect":"fail_closed"}}`)
	registry := []byte("automations:\n  tmf_experimental_paper_intraday_exposure_monitor:\n    exposure_wake_interval_minutes: 5\n    schedule_rule: FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;BYHOUR=8,9,10,11,12,13;BYMINUTE=0,5,10,15,20,25,30,35,40,45,50,55\n    external_market_window: 台北時間有交易工作日08:45–13:45\n  tmf_night_experimental_paper_exposure_monitor:\n    exposure_wake_interval_minutes: 5\n    schedule_window: 有效夜盤15:00至次日04:45，04:45後由分層歸零接管\n")
	contractPath := write("contract.yaml", contract)
	calendarPath := write("calendar.json", calendar)
	registryPath := write("REGISTRY.yaml", registry)
	value := map[string]any{
		"schema_version": 1,
		"runtime_id":     "AIQuantLabRuntime",
		"timezone":       "Asia/Taipei",
		"service": map[string]any{
			"name": "AIQuantLabRuntime", "account": `NT AUTHORITY\LocalService`, "start_type": "Manual",
			"required_state": "Stopped", "binary_path": "C:/ProgramData/AIQuantLab/bin/quant-runtime-service.exe",
		},
		"contract": map[string]any{"path": "contract.yaml", "sha256": digest(contract), "contract_id": "tmf-experimental-paper-automation-validation", "version": "2.13.3"},
		"calendar": map[string]any{"path": "calendar.json", "sha256": digest(calendar), "calendar_id": "taifex-futures-market-calendar", "year": 2026, "market": "TAIFEX"},
		"registry": map[string]any{"path": "REGISTRY.yaml", "sha256": digest(registry)},
		"plan":     map[string]any{"start_date": "2026-08-10", "end_date": "2026-08-10"},
		"schedules": []map[string]any{
			{"schedule_id": "day-pre-market", "session": "day", "scheduled_time": "08:15", "cycle_day_offset": 0},
			{"schedule_id": "day-open-state-gate", "session": "day", "scheduled_time": "08:45", "cycle_day_offset": 0},
			{"schedule_id": "day-close-state-gate", "session": "day", "scheduled_time": "13:45", "cycle_day_offset": 0},
			{"schedule_id": "day-exposure-monitor", "session": "day", "scheduled_time": nil, "cycle_day_offset": 0},
			{"schedule_id": "day-post-market", "session": "day", "scheduled_time": "18:45", "cycle_day_offset": 0},
			{"schedule_id": "night-pre-session", "session": "night", "scheduled_time": "14:15", "cycle_day_offset": 0},
			{"schedule_id": "night-entry-state-gate", "session": "night", "scheduled_time": "15:00", "cycle_day_offset": 0},
			{"schedule_id": "night-exposure-monitor", "session": "night", "scheduled_time": nil, "cycle_day_offset": 0},
			{"schedule_id": "night-force-flat-precheck", "session": "night", "scheduled_time": "04:45", "cycle_day_offset": 1},
			{"schedule_id": "night-force-flat-primary", "session": "night", "scheduled_time": "04:50", "cycle_day_offset": 1},
			{"schedule_id": "night-force-flat-safety", "session": "night", "scheduled_time": "04:55", "cycle_day_offset": 1},
			{"schedule_id": "night-zero-exposure-verification", "session": "night", "scheduled_time": "05:00", "cycle_day_offset": 1},
			{"schedule_id": "night-post-session", "session": "night", "scheduled_time": "05:10", "cycle_day_offset": 1},
		},
	}
	encoded, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	return RuntimeBundle{Config: write("runtime.json", encoded), Contract: contractPath, Calendar: calendarPath, Registry: registryPath}
}

func digest(content []byte) string {
	sum := sha256.Sum256(content)
	return hex.EncodeToString(sum[:])
}
