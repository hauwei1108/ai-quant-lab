package dashboard

import (
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

// markState says how far an account-level unrealized P&L can be trusted. Per
// lot marks are not persisted; the only mark is the latest verified account
// snapshot, whose model equity is floor(320000 + realized + unrealized).
type markState string

const (
	// markKnown: a snapshot at most markFreshness old, taken in a session.
	markKnown markState = "known"
	// markZeroFlat: no lot and no pending order; the value is 0.
	markZeroFlat markState = "zero_flat"
	// markLastSessionMark: now is outside every session and the snapshot
	// closes the last session (closedSessionClassify); the value is the
	// snapshot, labelled with its capture time.
	markLastSessionMark markState = "last_session_mark"
	// markStale: the snapshot is older than markFreshness in a session, or
	// does not close the last session; the value is unknown.
	markStale markState = "stale"
	// markUnknown: an order is pending, there is no snapshot, the snapshot
	// was captured after now, or the calendar cannot place now or the
	// snapshot.
	markUnknown markState = "unknown"
)

// markReason is why a mark withholds its value (PositionView.mark_reason,
// PortfolioAccountView.unrealized_reason). known, zero_flat and
// last_session_mark have none; stale is snapshot_stale or
// session_close_not_covered; unknown is one of the other four.
type markReason string

const (
	markReasonNone            markReason = ""
	markReasonPending         markReason = "pending_order"
	markReasonNoSnapshot      markReason = "no_snapshot"
	markReasonAfterNow        markReason = "snapshot_after_now"
	markReasonCalendar        markReason = "calendar_unavailable"
	markReasonStale           markReason = "snapshot_stale"
	markReasonCloseNotCovered markReason = "session_close_not_covered"
)

// The kind of mark that prices a held position (PositionView.mark_basis): the
// Portfolio book's account snapshot, or a non-Portfolio position's own
// observation time.
const (
	markBasisAccountSnapshot = "account_snapshot"
	markBasisObservation     = "observation"
)

// markFreshness is three Portfolio risk polls (multidaypaper.RiskPollInterval).
const markFreshness = 3 * multidaypaper.RiskPollInterval

// markClassify classifies the account mark at now for a book with lots held
// lots and a pending order or not, with the reason a value is withheld.
func markClassify(now time.Time, calendars *calendarSet, lots int, pending bool, snapshot *multidaypaper.AccountSnapshot) (markState, markReason) {
	switch {
	case pending:
		return markUnknown, markReasonPending
	case lots == 0:
		return markZeroFlat, markReasonNone
	case snapshot == nil || snapshot.CapturedAt.IsZero():
		return markUnknown, markReasonNoSnapshot
	case calendars == nil || now.IsZero():
		return markUnknown, markReasonCalendar
	case snapshot.CapturedAt.After(now):
		// A capture after now (a clock ahead of the reader's) measures no
		// poll gap up to now: it is no mark, in a session or outside every
		// session, nor of a past day's close (markClassifyForDate).
		return markUnknown, markReasonAfterNow
	}
	session, _, err := calendars.sessionAt(now)
	if err != nil {
		return markUnknown, markReasonCalendar
	}
	if session == "" {
		return closedSessionClassify(calendars, snapshot.CapturedAt, now)
	}
	capturedIn, _, err := calendars.sessionAt(snapshot.CapturedAt)
	if err != nil {
		return markUnknown, markReasonCalendar
	}
	if age := now.Sub(snapshot.CapturedAt); capturedIn != "" && age >= 0 && age <= markFreshness {
		return markKnown, markReasonNone
	}
	return markStale, markReasonStale
}

// closedSessionClassify classifies a snapshot as the mark of a session that
// has closed by end: the last session mark when the polls the Runtime runs
// between the capture and end (the inner poll windows, portfolio_equity.go)
// miss at most markFreshness, stale otherwise. It is the equity route's
// trailing-gap rule, so both routes agree on the same evidence.
func closedSessionClassify(calendars *calendarSet, capturedAt, end time.Time) (markState, markReason) {
	missed, err := calendars.innerPollOverlap(capturedAt, end)
	if err != nil {
		return markUnknown, markReasonCalendar
	}
	if missed > markFreshness {
		return markStale, markReasonCloseNotCovered
	}
	return markLastSessionMark, markReasonNone
}

// markClassifyForDate is the mark of the book at the end of a requested cycle
// day: on or after the current cycle day it is the mark at now; an earlier
// day's sessions are over, so a held book shows the mark of that day's day
// session close when the snapshot is one (closedSessionClassify). A capture
// after the close is that close's mark only within the same cycle day: from
// the next night session's open the market has moved on.
func markClassifyForDate(date, currentDay string, now time.Time, calendars *calendarSet, lots int, pending bool, snapshot *multidaypaper.AccountSnapshot) (markState, markReason) {
	if currentDay == "" || date >= currentDay {
		return markClassify(now, calendars, lots, pending, snapshot)
	}
	switch {
	case pending:
		return markUnknown, markReasonPending
	case lots == 0:
		return markZeroFlat, markReasonNone
	case snapshot == nil || snapshot.CapturedAt.IsZero():
		return markUnknown, markReasonNoSnapshot
	case calendars == nil:
		return markUnknown, markReasonCalendar
	case !now.IsZero() && snapshot.CapturedAt.After(now):
		return markUnknown, markReasonAfterNow
	}
	day, err := parseHistoryDate(date)
	if err != nil {
		return markUnknown, markReasonCalendar
	}
	window, err := calendars.window(day, "day")
	if err != nil {
		return markUnknown, markReasonCalendar
	}
	capturedDay, err := calendars.currentCycleDay(snapshot.CapturedAt)
	if err != nil {
		return markUnknown, markReasonCalendar
	}
	if capturedDay > date {
		return markStale, markReasonCloseNotCovered
	}
	return closedSessionClassify(calendars, snapshot.CapturedAt, window.CloseAt)
}

// markValueKnown reports whether a mark's unrealized value can be shown.
func markValueKnown(state markState) bool {
	return state == markKnown || state == markZeroFlat || state == markLastSessionMark
}
