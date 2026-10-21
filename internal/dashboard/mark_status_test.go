package dashboard

import (
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

func TestMarkStatus(t *testing.T) {
	set, _ := repositoryCalendars(t)
	snapshot := func(at time.Time) *multidaypaper.AccountSnapshot {
		return &multidaypaper.AccountSnapshot{SnapshotID: "mark", CapturedAt: at, VerifiedEquityTWD: 200_100, EquityVerified: true, Reconciled: true}
	}
	at := func(day, hour, minute int) time.Time { return time.Date(2026, 9, day, hour, minute, 0, 0, taipei) }
	cases := map[string]struct {
		now      time.Time
		calendar *calendarSet
		lots     int
		pending  bool
		snapshot *multidaypaper.AccountSnapshot
		want     markState
	}{
		"pending":              {at(21, 10, 0), &set, 1, true, snapshot(at(21, 9, 59)), markUnknown},
		"pending_flat":         {at(21, 10, 0), &set, 0, true, snapshot(at(21, 9, 59)), markUnknown},
		"flat":                 {at(21, 10, 0), &set, 0, false, nil, markZeroFlat},
		"no_snapshot":          {at(21, 10, 0), &set, 1, false, nil, markUnknown},
		"no_calendar":          {at(21, 10, 0), &calendarSet{}, 1, false, snapshot(at(21, 9, 59)), markUnknown},
		"day_fresh":            {at(21, 10, 0), &set, 1, false, snapshot(at(21, 9, 58)), markKnown},
		"day_stale":            {at(21, 10, 0), &set, 1, false, snapshot(at(21, 9, 56)), markStale},
		"captured_before_open": {at(21, 8, 46), &set, 1, false, snapshot(at(21, 8, 44)), markStale},
		"night_fresh":          {at(21, 22, 0), &set, 2, false, snapshot(at(21, 21, 59)), markKnown},
		"night_after_midnight": {at(22, 4, 30), &set, 1, false, snapshot(at(22, 4, 29)), markKnown},
		"between_sessions":     {at(21, 14, 30), &set, 1, false, snapshot(at(21, 13, 40)), markLastSessionMark},
		"saturday_morning":     {at(19, 6, 0), &set, 1, false, snapshot(at(19, 4, 59)), markLastSessionMark},
		"weekend":              {at(20, 12, 0), &set, 1, false, snapshot(at(19, 4, 59)), markLastSessionMark},
		"closing_poll":         {at(21, 13, 46), &set, 1, false, snapshot(at(21, 13, 38)), markLastSessionMark},
		// A mark that went stale in the session stays stale once it closes:
		// the polls from 09:30 to the close are missing.
		"stale_before_close_stays_stale_after_close": {at(21, 13, 46), &set, 1, false, snapshot(at(21, 9, 30)), markStale},
		"stale_night_over_weekend":                   {at(20, 12, 0), &set, 1, false, snapshot(at(18, 23, 0)), markStale},
		"stale_day_before_night":                     {at(21, 14, 30), &set, 1, false, snapshot(at(21, 13, 30)), markStale},
		"no_calendar_outside_sessions":               {at(21, 14, 30), &calendarSet{}, 1, false, snapshot(at(21, 13, 40)), markUnknown},
		// A snapshot captured after now (a clock ahead of the reader's) prices
		// nothing yet: no poll gap can be measured from it.
		"future_snapshot_between_sessions": {at(21, 14, 30), &set, 1, false, snapshot(at(21, 14, 40)), markUnknown},
		"future_snapshot_on_weekend":       {at(19, 12, 0), &set, 1, false, snapshot(at(21, 8, 46)), markUnknown},
		"future_snapshot_in_session":       {at(21, 10, 0), &set, 1, false, snapshot(at(21, 10, 0).Add(time.Second)), markUnknown},
	}
	if got := markStatus(at(21, 13, 30), &set, 1, false, snapshot(at(21, 9, 30))); got != markStale {
		t.Fatalf("a stale mark in the session: %s", got)
	}
	for name, test := range cases {
		if got := markStatus(test.now, test.calendar, test.lots, test.pending, test.snapshot); got != test.want {
			t.Fatalf("%s: %s, want %s", name, got, test.want)
		}
	}
	held := snapshot(at(18, 13, 40))
	if got := markForDate("2026-09-18", "2026-09-21", at(21, 10, 0), &set, 1, false, held); got != markLastSessionMark {
		t.Fatalf("a past day's held book: %s", got)
	}
	if got := markForDate("2026-09-21", "2026-09-21", at(21, 10, 0), &set, 1, false, held); got != markStale {
		t.Fatalf("the current day's old mark: %s", got)
	}
	// A past day's mark captured after its close (the closing poll) is
	// still that close's mark.
	if got := markForDate("2026-09-18", "2026-09-21", at(21, 10, 0), &set, 1, false, snapshot(at(18, 13, 46))); got != markLastSessionMark {
		t.Fatalf("a past day's post-close mark: %s", got)
	}
	if got := markForDate("2026-09-18", "2026-09-21", at(21, 10, 0), &set, 1, true, held); got != markUnknown {
		t.Fatalf("a past day with a pending order: %s", got)
	}
	// A past day's mark is its day session close: a snapshot from earlier in
	// that session, or from an earlier day, is stale.
	if got := markForDate("2026-09-18", "2026-09-21", at(21, 10, 0), &set, 1, false, snapshot(at(18, 9, 30))); got != markStale {
		t.Fatalf("a past day's mark taken hours before its close: %s", got)
	}
	if got := markForDate("2026-09-18", "2026-09-21", at(21, 10, 0), &set, 1, false, snapshot(at(17, 13, 40))); got != markStale {
		t.Fatalf("a past day's book priced by the day before: %s", got)
	}
	for _, state := range []markState{markKnown, markZeroFlat, markLastSessionMark} {
		if !markValueKnown(state) {
			t.Fatalf("%s hides its value", state)
		}
	}
	for _, state := range []markState{markStale, markUnknown} {
		if markValueKnown(state) {
			t.Fatalf("%s shows a value", state)
		}
	}
}
