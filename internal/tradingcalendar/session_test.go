package tradingcalendar

import (
	"testing"
	"time"
)

func TestNightExchangeDatePreservesFridaySessionAcrossMidnight(t *testing.T) {
	calendar, err := Load("../../rules/calendars/taifex-2026.json")
	if err != nil {
		t.Fatal(err)
	}
	date := time.Date(2026, 9, 21, 0, 0, 0, 0, taipeiLocation)
	window, err := calendar.Window(date, "night")
	if err != nil {
		t.Fatal(err)
	}
	if window.TradingDate != "2026-09-21" || window.OpenAt.Format(time.RFC3339) != "2026-09-18T15:00:00+08:00" || window.CloseAt.Format(time.RFC3339) != "2026-09-19T05:00:00+08:00" {
		t.Fatalf("night was mapped to the wrong physical window: %+v", window)
	}
	if !window.Contains(window.OpenAt.Add(10*time.Hour)) || window.Contains(window.CloseAt) {
		t.Fatal("midnight or session-end membership is incorrect")
	}
	next, err := calendar.NextTradingDate(window.OpenAt)
	if err != nil || next.Format(time.DateOnly) != window.TradingDate {
		t.Fatalf("night anchor failed to recover exchange date: %v %v", next, err)
	}
}

func TestSessionWindowRejectsUnknownYearAndClosedDay(t *testing.T) {
	calendar, err := Load("../../rules/calendars/taifex-2026.json")
	if err != nil {
		t.Fatal(err)
	}
	for _, value := range []string{"2026-09-20", "2027-01-04"} {
		day, _ := time.ParseInLocation(time.DateOnly, value, taipeiLocation)
		if _, err := calendar.Window(day, "night"); err == nil {
			t.Fatalf("unverified session was accepted: %s", value)
		}
	}
}
