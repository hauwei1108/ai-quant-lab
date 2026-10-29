package dashboard

import (
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

// TestMarkClassify: each state with the reason it withholds a value; known,
// zero_flat and last_session_mark have none.
func TestMarkClassify(t *testing.T) {
	set, _ := repositoryCalendars(t)
	snapshot := func(at time.Time) *multidaypaper.AccountSnapshot {
		return &multidaypaper.AccountSnapshot{SnapshotID: "mark", CapturedAt: at, VerifiedEquityTWD: 320_100, EquityVerified: true, Reconciled: true}
	}
	at := func(day, hour, minute int) time.Time { return time.Date(2026, 9, day, hour, minute, 0, 0, taipei) }
	cases := map[string]struct {
		now      time.Time
		calendar *calendarSet
		lots     int
		pending  bool
		snapshot *multidaypaper.AccountSnapshot
		want     markState
		reason   markReason
	}{
		"pending":              {at(21, 10, 0), &set, 1, true, snapshot(at(21, 9, 59)), markUnknown, markReasonPending},
		"pending_flat":         {at(21, 10, 0), &set, 0, true, snapshot(at(21, 9, 59)), markUnknown, markReasonPending},
		"flat":                 {at(21, 10, 0), &set, 0, false, nil, markZeroFlat, markReasonNone},
		"no_snapshot":          {at(21, 10, 0), &set, 1, false, nil, markUnknown, markReasonNoSnapshot},
		"no_calendar":          {at(21, 10, 0), &calendarSet{}, 1, false, snapshot(at(21, 9, 59)), markUnknown, markReasonCalendar},
		"day_fresh":            {at(21, 10, 0), &set, 1, false, snapshot(at(21, 9, 58)), markKnown, markReasonNone},
		"day_stale":            {at(21, 10, 0), &set, 1, false, snapshot(at(21, 9, 56)), markStale, markReasonStale},
		"captured_before_open": {at(21, 8, 46), &set, 1, false, snapshot(at(21, 8, 44)), markStale, markReasonStale},
		"night_fresh":          {at(21, 22, 0), &set, 2, false, snapshot(at(21, 21, 59)), markKnown, markReasonNone},
		"night_after_midnight": {at(22, 4, 30), &set, 1, false, snapshot(at(22, 4, 29)), markKnown, markReasonNone},
		"between_sessions":     {at(21, 14, 30), &set, 1, false, snapshot(at(21, 13, 40)), markLastSessionMark, markReasonNone},
		"saturday_morning":     {at(19, 6, 0), &set, 1, false, snapshot(at(19, 4, 59)), markLastSessionMark, markReasonNone},
		"weekend":              {at(20, 12, 0), &set, 1, false, snapshot(at(19, 4, 59)), markLastSessionMark, markReasonNone},
		"closing_poll":         {at(21, 13, 46), &set, 1, false, snapshot(at(21, 13, 38)), markLastSessionMark, markReasonNone},
		// A mark that went stale in the session stays stale once it closes:
		// the polls from 09:30 to the close are missing.
		"stale_before_close_stays_stale_after_close": {at(21, 13, 46), &set, 1, false, snapshot(at(21, 9, 30)), markStale, markReasonCloseNotCovered},
		"stale_night_over_weekend":                   {at(20, 12, 0), &set, 1, false, snapshot(at(18, 23, 0)), markStale, markReasonCloseNotCovered},
		"stale_day_before_night":                     {at(21, 14, 30), &set, 1, false, snapshot(at(21, 13, 30)), markStale, markReasonCloseNotCovered},
		"no_calendar_outside_sessions":               {at(21, 14, 30), &calendarSet{}, 1, false, snapshot(at(21, 13, 40)), markUnknown, markReasonCalendar},
		// A snapshot captured after now (a clock ahead of the reader's) prices
		// nothing yet: no poll gap can be measured from it.
		"future_snapshot_between_sessions": {at(21, 14, 30), &set, 1, false, snapshot(at(21, 14, 40)), markUnknown, markReasonAfterNow},
		"future_snapshot_on_weekend":       {at(19, 12, 0), &set, 1, false, snapshot(at(21, 8, 46)), markUnknown, markReasonAfterNow},
		"future_snapshot_in_session":       {at(21, 10, 0), &set, 1, false, snapshot(at(21, 10, 0).Add(time.Second)), markUnknown, markReasonAfterNow},
	}
	if got, reason := markClassify(at(21, 13, 30), &set, 1, false, snapshot(at(21, 9, 30))); got != markStale || reason != markReasonStale {
		t.Fatalf("a stale mark in the session: %s %q", got, reason)
	}
	// A nil calendar set and a zero now place nothing.
	if got, reason := markClassify(at(21, 10, 0), nil, 1, false, snapshot(at(21, 9, 59))); got != markUnknown || reason != markReasonCalendar {
		t.Fatalf("a nil calendar set: %s %q", got, reason)
	}
	if got, reason := markClassify(time.Time{}, &set, 1, false, snapshot(at(21, 9, 59))); got != markUnknown || reason != markReasonCalendar {
		t.Fatalf("a zero now: %s %q", got, reason)
	}
	for name, test := range cases {
		if got, reason := markClassify(test.now, test.calendar, test.lots, test.pending, test.snapshot); got != test.want || reason != test.reason {
			t.Fatalf("%s: %s %q, want %s %q", name, got, reason, test.want, test.reason)
		}
	}
	held := snapshot(at(18, 13, 40))
	forDate := []struct {
		name     string
		date     string
		lots     int
		pending  bool
		snapshot *multidaypaper.AccountSnapshot
		calendar *calendarSet
		want     markState
		reason   markReason
	}{
		{"a past day's held book", "2026-09-18", 1, false, held, &set, markLastSessionMark, markReasonNone},
		{"the current day's old mark", "2026-09-21", 1, false, held, &set, markStale, markReasonStale},
		// A past day's mark captured after its close (the closing poll) is
		// still that close's mark.
		{"a past day's post-close mark", "2026-09-18", 1, false, snapshot(at(18, 13, 46)), &set, markLastSessionMark, markReasonNone},
		{"a past day with a pending order", "2026-09-18", 1, true, held, &set, markUnknown, markReasonPending},
		{"a past day flat", "2026-09-18", 0, false, nil, &set, markZeroFlat, markReasonNone},
		{"a past day without a snapshot", "2026-09-18", 1, false, nil, &set, markUnknown, markReasonNoSnapshot},
		{"a past day without calendars", "2026-09-18", 1, false, held, nil, markUnknown, markReasonCalendar},
		{"a past day the calendar cannot place", "2026-09-18", 1, false, held, &calendarSet{}, markUnknown, markReasonCalendar},
		// A past day's mark is its day session close: a snapshot from earlier
		// in that session, or from an earlier day, does not cover it.
		{"a past day's mark taken hours before its close", "2026-09-18", 1, false, snapshot(at(18, 9, 30)), &set, markStale, markReasonCloseNotCovered},
		{"a past day's book priced by the day before", "2026-09-18", 1, false, snapshot(at(17, 13, 40)), &set, markStale, markReasonCloseNotCovered},
		// A capture after now (a clock ahead of the reader's) is no mark of a
		// past close either, though no poll window lies between that close
		// and the capture.
		{"a past day's mark captured after now", "2026-09-18", 1, false, snapshot(at(25, 9, 0)), &set, markUnknown, markReasonAfterNow},
		// After the close the mark holds until the next night session opens
		// (Friday 15:00 opens Monday's cycle); from then on the market moved.
		{"a past day's mark taken before the next night open", "2026-09-18", 1, false, snapshot(at(18, 14, 59)), &set, markLastSessionMark, markReasonNone},
		{"a past day's book priced at the next night open", "2026-09-18", 1, false, snapshot(at(18, 15, 0)), &set, markStale, markReasonCloseNotCovered},
		{"a past day's book priced in the next cycle day", "2026-09-18", 1, false, snapshot(at(19, 3, 0)), &set, markStale, markReasonCloseNotCovered},
	}
	for _, test := range forDate {
		if got, reason := markClassifyForDate(test.date, "2026-09-21", at(21, 10, 0), test.calendar, test.lots, test.pending, test.snapshot); got != test.want || reason != test.reason {
			t.Fatalf("%s: %s %q, want %s %q", test.name, got, reason, test.want, test.reason)
		}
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
