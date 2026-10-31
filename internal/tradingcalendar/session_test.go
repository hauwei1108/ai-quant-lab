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
	friday := time.Date(2026, 9, 18, 15, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	saturday := time.Date(2026, 9, 19, 4, 50, 0, 0, friday.Location())
	for _, observed := range []time.Time{friday, saturday} {
		resolved, resolveErr := calendar.ExchangeTradingDateAt(observed, "night")
		if resolveErr != nil || resolved.Format(time.DateOnly) != "2026-09-21" {
			t.Fatalf("%s resolved to %v err=%v", observed, resolved, resolveErr)
		}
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

func TestNightExchangeDateRejectsHolidayEveOutsideTheVerifiedWindow(t *testing.T) {
	calendar, err := Load("../../rules/calendars/taifex-2026.json")
	if err != nil {
		t.Fatal(err)
	}
	zone := time.FixedZone("Asia/Taipei", 8*60*60)
	for _, at := range []time.Time{
		time.Date(2026, 9, 24, 15, 0, 0, 0, zone),
		time.Date(2026, 9, 25, 4, 59, 59, 0, zone),
		time.Date(2026, 9, 24, 7, 0, 0, 0, time.UTC),
		time.Date(2026, 9, 24, 20, 59, 59, 0, time.UTC),
	} {
		resolved, resolveErr := calendar.ExchangeTradingDateAt(at, "night")
		if resolveErr != nil || resolved.Format(time.DateOnly) != "2026-09-29" {
			t.Fatalf("verified long-holiday night window rejected: at=%s date=%s err=%v", at, resolved, resolveErr)
		}
	}
	for _, at := range []time.Time{
		time.Date(2026, 9, 24, 14, 59, 59, 0, zone),
		time.Date(2026, 9, 25, 5, 0, 0, 0, zone),
		time.Date(2026, 9, 28, 15, 0, 0, 0, zone),
		time.Date(2026, 12, 31, 15, 0, 0, 0, zone),
	} {
		if resolved, resolveErr := calendar.ExchangeTradingDateAt(at, "night"); resolveErr == nil {
			t.Fatalf("instant outside the verified window resolved: at=%s date=%s", at, resolved)
		}
	}
}

func TestLastTradingDateOfMonthFollowsTheExchangeCalendar(t *testing.T) {
	calendar, err := Load("../../rules/calendars/taifex-2026.json")
	if err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		date string
		last bool
	}{
		{"2026-10-16", false}, {"2026-10-30", true}, {"2026-11-27", false}, {"2026-11-30", true},
		{"2026-12-30", false}, {"2026-12-31", true}, {"2026-11-28", false}, {"2026-01-30", true},
	} {
		at, _ := time.ParseInLocation(time.DateOnly, tc.date, taipeiLocation)
		last, err := calendar.IsLastTradingDateOfMonth(at)
		if err != nil || last != tc.last {
			t.Fatalf("%s: last=%v err=%v want %v", tc.date, last, err, tc.last)
		}
	}
}
