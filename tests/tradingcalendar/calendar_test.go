package tradingcalendartest

import (
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

func TestCalendarRejectsWeekendScheduledHolidayExtraordinaryClosureAndUnknownYear(t *testing.T) {
	path := filepath.Join(t.TempDir(), "calendar.json")
	if err := os.WriteFile(path, []byte(calendarJSON()), 0o600); err != nil {
		t.Fatal(err)
	}
	calendar, err := tradingcalendar.Load(path)
	if err != nil {
		t.Fatal(err)
	}
	for _, value := range []string{"2026-01-03", "2026-02-16", "2026-07-10"} {
		date := mustDate(t, value)
		open, err := calendar.IsTradingDate(date)
		if err != nil || open {
			t.Fatalf("%s open=%v err=%v", value, open, err)
		}
	}
	if open, err := calendar.IsTradingDate(mustDate(t, "2026-07-13")); err != nil || !open {
		t.Fatalf("weekday open=%v err=%v", open, err)
	}
	if _, err := calendar.IsTradingDate(mustDate(t, "2027-01-04")); err == nil {
		t.Fatal("unknown year was accepted")
	}
}

func TestCalendarStrictlyRejectsMissingRuntimePolicy(t *testing.T) {
	path := filepath.Join(t.TempDir(), "calendar.json")
	if err := os.WriteFile(path, []byte(`{"calendar_id":"taifex-futures-market-calendar","version":"2026.1","year":2026,"market":"TAIFEX","known_through":"2026-07-24","scheduled_non_trading_dates":[],"extraordinary_non_trading_dates":[],"sources":[]}`), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := tradingcalendar.Load(path); err == nil {
		t.Fatal("incomplete calendar was accepted")
	}
}

func calendarJSON() string {
	return `{"calendar_id":"taifex-futures-market-calendar","version":"2026.1","year":2026,"market":"TAIFEX","known_through":"2026-07-24","scheduled_non_trading_dates":["2026-02-16"],"extraordinary_non_trading_dates":[{"date":"2026-07-10","reason":"颱風休市","announced_at":"2026-07-09"}],"sources":[],"runtime_policy":{"weekends_are_non_trading":true,"future_scheduled_dates_are_verified_as_of_known_through":true,"emergency_closure_monitoring_still_required":true,"unknown_year_effect":"fail_closed"}}`
}
func mustDate(t *testing.T, value string) time.Time {
	t.Helper()
	date, err := time.Parse("2006-01-02", value)
	if err != nil {
		t.Fatal(err)
	}
	return date
}
