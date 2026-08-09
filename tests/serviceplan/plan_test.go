package serviceplantest

import (
	"crypto/sha256"
	"encoding/hex"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/serviceplan"
)

func TestLoadAndExpandPreservesFixedSchedulesAndMapsCrossMidnightToPriorTradingDate(t *testing.T) {
	dir := t.TempDir()
	contractPath := write(t, dir, "contract.yaml", []byte("frozen-contract"))
	calendarPath := write(t, dir, "calendar.json", []byte(calendarJSON()))
	registryPath := write(t, dir, "REGISTRY.yaml", []byte("frozen-registry"))
	configPath := write(t, dir, "runtime.json", []byte(configJSON(contractPath, digest(t, contractPath), calendarPath, digest(t, calendarPath), registryPath, digest(t, registryPath))))
	loaded, err := serviceplan.Load(configPath)
	if err != nil {
		t.Fatal(err)
	}
	plan, err := loaded.Expand(mustDate(t, "2026-08-10"))
	if err != nil {
		t.Fatal(err)
	}
	if len(plan.Jobs) != 21 {
		t.Fatalf("jobs=%d", len(plan.Jobs))
	}
	assertJob(t, plan, "day-pre-market", "2026-08-10T08:15:00+08:00", "2026-08-10")
	assertJob(t, plan, "night-force-flat-primary", "2026-08-11T04:50:00+08:00", "2026-08-10")
	assertJob(t, plan, "night-exposure-monitor", "2026-08-10T15:00:00+08:00", "2026-08-10")
	for _, job := range plan.Jobs {
		if job.ScheduleID == "night-exposure-monitor" && (!job.CrossMidnight || job.WindowEnd.Format(time.RFC3339) != "2026-08-11T04:45:00+08:00" || job.Cadence != 5*time.Minute) {
			t.Fatalf("night monitor=%#v", job)
		}
	}
	if len(loaded.Templates()) != 13 {
		t.Fatalf("templates=%d", len(loaded.Templates()))
	}
}

func TestNonTradingDateHasNoJobsAndHashDriftFailsClosed(t *testing.T) {
	dir := t.TempDir()
	contractPath := write(t, dir, "contract.yaml", []byte("frozen-contract"))
	calendarPath := write(t, dir, "calendar.json", []byte(calendarJSON()))
	registryPath := write(t, dir, "REGISTRY.yaml", []byte("frozen-registry"))
	configPath := write(t, dir, "runtime.json", []byte(configJSON(contractPath, digest(t, contractPath), calendarPath, digest(t, calendarPath), registryPath, digest(t, registryPath))))
	loaded, err := serviceplan.Load(configPath)
	if err != nil {
		t.Fatal(err)
	}
	plan, err := loaded.Expand(mustDate(t, "2026-08-08"))
	if err != nil || len(plan.Jobs) != 0 {
		t.Fatalf("plan=%#v err=%v", plan, err)
	}
	if err = os.WriteFile(contractPath, []byte("drift"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err = serviceplan.Load(configPath); err == nil {
		t.Fatal("contract drift was accepted")
	}
}

func TestRetryUsesSameScheduleIDWithAttemptTwoAndSkipsTerminalPrimary(t *testing.T) {
	dir := t.TempDir()
	contractPath := write(t, dir, "contract.yaml", []byte("frozen-contract"))
	calendarPath := write(t, dir, "calendar.json", []byte(calendarJSON()))
	registryPath := write(t, dir, "REGISTRY.yaml", []byte("frozen-registry"))
	configPath := write(t, dir, "runtime.json", []byte(configJSON(contractPath, digest(t, contractPath), calendarPath, digest(t, calendarPath), registryPath, digest(t, registryPath))))
	loaded, err := serviceplan.Load(configPath)
	if err != nil {
		t.Fatal(err)
	}
	plan, err := loaded.Expand(mustDate(t, "2026-08-10"))
	if err != nil {
		t.Fatal(err)
	}
	found := false
	for _, job := range plan.Jobs {
		if job.ScheduleID == "day-pre-market" && job.TriggerKind == "missing_start_retry" {
			found = job.Attempt == 0 && job.ScheduledAt.Format(time.RFC3339) == "2026-08-10T08:18:00+08:00"
		}
	}
	if !found {
		t.Fatal("retry projection missing")
	}
	for _, job := range plan.Runnable(func(id string) bool { return id == "day-pre-market" }) {
		if job.ScheduleID == "day-pre-market" && job.TriggerKind == "missing_start_retry" {
			t.Fatal("terminal primary did not short-circuit retry")
		}
	}
}

func assertJob(t *testing.T, plan serviceplan.Plan, id, at, tradingDate string) {
	t.Helper()
	for _, job := range plan.Jobs {
		if job.ScheduleID == id {
			if job.ScheduledAt.Format(time.RFC3339) != at || job.TradingDate != tradingDate {
				t.Fatalf("job=%#v", job)
			}
			return
		}
	}
	t.Fatalf("missing %s", id)
}
func write(t *testing.T, dir, name string, data []byte) string {
	t.Helper()
	path := filepath.Join(dir, name)
	if err := os.WriteFile(path, data, 0o600); err != nil {
		t.Fatal(err)
	}
	return path
}
func digest(t *testing.T, path string) string {
	t.Helper()
	content, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256(content)
	return hex.EncodeToString(sum[:])
}
func mustDate(t *testing.T, value string) time.Time {
	t.Helper()
	value += "T00:00:00+08:00"
	parsed, err := time.Parse(time.RFC3339, value)
	if err != nil {
		t.Fatal(err)
	}
	return parsed
}
func calendarJSON() string {
	return `{"calendar_id":"taifex-futures-market-calendar","version":"2026.1","year":2026,"market":"TAIFEX","known_through":"2026-12-31","scheduled_non_trading_dates":[],"extraordinary_non_trading_dates":[],"sources":[],"runtime_policy":{"weekends_are_non_trading":true,"future_scheduled_dates_are_verified_as_of_known_through":true,"emergency_closure_monitoring_still_required":true,"unknown_year_effect":"fail_closed"}}`
}
func configJSON(contractPath, contractSHA, calendarPath, calendarSHA, registryPath, registrySHA string) string {
	contractPath = filepath.ToSlash(contractPath)
	calendarPath = filepath.ToSlash(calendarPath)
	registryPath = filepath.ToSlash(registryPath)
	return `{"schema_version":1,"runtime_id":"AIQuantLabRuntime","timezone":"Asia/Taipei","service":{"name":"AIQuantLabRuntime","account":"NT AUTHORITY\\LocalService","start_type":"Manual","required_state":"Stopped","binary_path":"C:/ProgramData/AIQuantLab/bin/quant-runtime-service.exe"},"contract":{"path":"` + contractPath + `","sha256":"` + contractSHA + `","contract_id":"tmf-experimental-paper-automation-validation","version":"2.13.3"},"calendar":{"path":"` + calendarPath + `","sha256":"` + calendarSHA + `","calendar_id":"taifex-futures-market-calendar","year":2026,"market":"TAIFEX"},"registry":{"path":"` + registryPath + `","sha256":"` + registrySHA + `"},"plan":{"start_date":"2026-01-01","end_date":"2026-12-31"},"schedules":[{"schedule_id":"day-pre-market","session":"day","scheduled_time":"08:15","cycle_day_offset":0},{"schedule_id":"day-open-state-gate","session":"day","scheduled_time":"08:45","cycle_day_offset":0},{"schedule_id":"day-close-state-gate","session":"day","scheduled_time":"13:45","cycle_day_offset":0},{"schedule_id":"day-exposure-monitor","session":"day","scheduled_time":null,"cycle_day_offset":0},{"schedule_id":"day-post-market","session":"day","scheduled_time":"18:45","cycle_day_offset":0},{"schedule_id":"night-pre-session","session":"night","scheduled_time":"14:15","cycle_day_offset":0},{"schedule_id":"night-entry-state-gate","session":"night","scheduled_time":"15:00","cycle_day_offset":0},{"schedule_id":"night-exposure-monitor","session":"night","scheduled_time":null,"cycle_day_offset":0},{"schedule_id":"night-force-flat-precheck","session":"night","scheduled_time":"04:45","cycle_day_offset":1},{"schedule_id":"night-force-flat-primary","session":"night","scheduled_time":"04:50","cycle_day_offset":1},{"schedule_id":"night-force-flat-safety","session":"night","scheduled_time":"04:55","cycle_day_offset":1},{"schedule_id":"night-zero-exposure-verification","session":"night","scheduled_time":"05:00","cycle_day_offset":1},{"schedule_id":"night-post-session","session":"night","scheduled_time":"05:10","cycle_day_offset":1}]}`
}
