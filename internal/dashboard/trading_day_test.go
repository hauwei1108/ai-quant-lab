package dashboard

import (
	"errors"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

func repositoryCalendars(t *testing.T) (calendarSet, tradingcalendar.Calendar) {
	t.Helper()
	root, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	set := loadCalendarSet(root)
	if set.loadErr != nil {
		t.Fatal(set.loadErr)
	}
	calendar, err := tradingcalendar.Load(filepath.Join(root, "rules/calendars/taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	return set, calendar
}

func sameDayResult(left time.Time, leftErr error, right time.Time, rightErr error) bool {
	if (leftErr != nil) != (rightErr != nil) {
		return false
	}
	return leftErr != nil || left.Format(time.DateOnly) == right.Format(time.DateOnly)
}

// TestCalendarSetMatchesTradingCalendar2026: within the loaded year the
// calendar set answers exactly as tradingcalendar for every date and both
// sessions. At the end of the year the single-year calendar cannot look into
// 2027 and fails closed, while the set reads taifex-2027.json; there the set
// only has to agree whenever the single-year calendar has an answer.
func TestCalendarSetMatchesTradingCalendar2026(t *testing.T) {
	set, calendar := repositoryCalendars(t)
	yearEnd := time.Date(2026, 12, 24, 0, 0, 0, 0, taipei)
	strict := true
	sameDayResult := func(left time.Time, leftErr error, right time.Time, rightErr error) bool {
		if !strict && leftErr != nil && rightErr == nil {
			return right.Year() == 2027
		}
		return sameDayResult(left, leftErr, right, rightErr)
	}
	for day := time.Date(2026, 1, 1, 0, 0, 0, 0, taipei); day.Year() == 2026; day = day.AddDate(0, 0, 1) {
		date := day.Format(time.DateOnly)
		if !day.Before(yearEnd) {
			strict = false
		}
		want, wantErr := calendar.IsTradingDate(day)
		got, gotErr := set.isTradingDay(day)
		if want != got || (wantErr != nil) != (gotErr != nil) {
			t.Fatalf("%s: trading %v/%v", date, want, got)
		}
		wantNext, wantNextErr := calendar.NextTradingDate(day)
		gotNext, gotNextErr := set.next(day)
		if !sameDayResult(wantNext, wantNextErr, gotNext, gotNextErr) {
			t.Fatalf("%s: next %v %v / %v %v", date, wantNext, wantNextErr, gotNext, gotNextErr)
		}
		wantPrevious, wantPreviousErr := calendar.PreviousTradingDate(day)
		gotPrevious, gotPreviousErr := set.previous(day)
		if !sameDayResult(wantPrevious, wantPreviousErr, gotPrevious, gotPreviousErr) {
			t.Fatalf("%s: previous %v %v / %v %v", date, wantPrevious, wantPreviousErr, gotPrevious, gotPreviousErr)
		}
		for _, session := range []string{"day", "night"} {
			wantWindow, wantErr := calendar.Window(day, session)
			gotWindow, gotErr := set.window(day, session)
			if wantErr != nil && gotErr == nil && !day.Before(yearEnd) {
				continue
			}
			if (wantErr != nil) != (gotErr != nil) || wantErr == nil && (!wantWindow.OpenAt.Equal(gotWindow.OpenAt) || !wantWindow.CloseAt.Equal(gotWindow.CloseAt) || wantWindow.TradingDate != gotWindow.TradingDate) {
				t.Fatalf("%s %s: window %+v %v / %+v %v", date, session, wantWindow, wantErr, gotWindow, gotErr)
			}
		}
		for _, clock := range []time.Duration{2 * time.Hour, 4*time.Hour + 59*time.Minute, 6 * time.Hour, 9 * time.Hour, 14*time.Hour + 30*time.Minute, 15 * time.Hour, 22 * time.Hour} {
			at := day.Add(clock)
			for _, session := range []string{"day", "night"} {
				want, wantErr := calendar.ExchangeTradingDateAt(at, session)
				got, gotErr := set.exchangeTradingDateAt(at, session)
				if !sameDayResult(want, wantErr, got, gotErr) {
					t.Fatalf("%s %s: exchange date %v %v / %v %v", at, session, want, wantErr, got, gotErr)
				}
			}
		}
	}
}

// TestCurrentCycleDay: the cycle day moves to the next trading day at 15:00
// and skips weekends and holidays; a year without a calendar is unavailable.
func TestCurrentCycleDay(t *testing.T) {
	set, _ := repositoryCalendars(t)
	cases := []struct {
		at   time.Time
		want string
	}{
		{time.Date(2026, 9, 21, 14, 59, 0, 0, taipei), "2026-09-21"},
		{time.Date(2026, 9, 21, 15, 0, 0, 0, taipei), "2026-09-22"},
		{time.Date(2026, 9, 19, 2, 0, 0, 0, taipei), "2026-09-21"},
		{time.Date(2026, 9, 20, 12, 0, 0, 0, taipei), "2026-09-21"},
		{time.Date(2026, 9, 25, 10, 0, 0, 0, taipei), "2026-09-29"},
		{time.Date(2026, 9, 24, 16, 0, 0, 0, taipei), "2026-09-29"},
		{time.Date(2026, 9, 22, 2, 0, 0, 0, taipei), "2026-09-22"},
	}
	for _, test := range cases {
		if got, err := set.currentCycleDay(test.at); err != nil || got != test.want {
			t.Fatalf("%s: %s %v, want %s", test.at, got, err, test.want)
		}
	}
	if got, err := set.currentCycleDay(time.Date(2026, 12, 31, 15, 30, 0, 0, taipei)); err != nil || got != "2027-01-04" {
		t.Fatalf("2026-12-31 15:30: %s %v", got, err)
	}
	if next, err := set.next(time.Date(2027, 2, 1, 0, 0, 0, 0, taipei)); err != nil || next.Format(time.DateOnly) != "2027-02-11" {
		t.Fatalf("after the last session before the 2027 Lunar New Year: %s %v", next, err)
	}
	for _, at := range []time.Time{time.Date(2027, 12, 30, 15, 30, 0, 0, taipei), time.Date(2028, 1, 3, 10, 0, 0, 0, taipei)} {
		if got, err := set.currentCycleDay(at); !errors.Is(err, errCalendarUnavailable) {
			t.Fatalf("%s: %s %v", at, got, err)
		}
	}
	if got, err := set.currentCycleDay(time.Date(2027, 12, 30, 14, 0, 0, 0, taipei)); err != nil || got != "2027-12-30" {
		t.Fatalf("2027-12-30 14:00: %s %v", got, err)
	}
	days := set.tradingDays("2027-12-29", "2028-01-04")
	if len(days) != 4 || days[1].calendarUnavailable || days[1].date != "2027-12-30" || !days[2].calendarUnavailable || days[2].date != "2028-01-03" || days[3].date != "2028-01-04" {
		t.Fatalf("days %+v", days)
	}
	if deadline, err := set.finalizeDeadline("2026-09-21"); err != nil || !deadline.Equal(time.Date(2026, 9, 21, 15, 0, 0, 0, taipei)) {
		t.Fatalf("deadline %s %v", deadline, err)
	}
	if empty := loadCalendarSet(""); len(empty.years) != 0 {
		t.Fatal("no root loads no calendar")
	}
}
