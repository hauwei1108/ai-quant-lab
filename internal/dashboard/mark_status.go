package dashboard

import (
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

// markState says how far an account-level unrealized P&L can be trusted. Per
// lot marks are not persisted; the only mark is the latest verified account
// snapshot, whose model equity is floor(200000 + realized + unrealized).
type markState string

const (
	// markKnown: a snapshot at most markFreshness old, taken in a session.
	markKnown markState = "known"
	// markZeroFlat: no lot and no pending order; the value is 0.
	markZeroFlat markState = "zero_flat"
	// markLastSessionMark: now is outside every session; the value is the
	// last snapshot, labelled with its capture time.
	markLastSessionMark markState = "last_session_mark"
	// markStale: now is in a session and the snapshot is older than
	// markFreshness; the value is unknown.
	markStale markState = "stale"
	// markUnknown: an order is pending, there is no snapshot, or the
	// calendar cannot place now or the snapshot.
	markUnknown markState = "unknown"
)

// markFreshness is three Portfolio risk polls (multidaypaper.RiskPollInterval).
const markFreshness = 3 * multidaypaper.RiskPollInterval

// markStatus classifies the account mark at now for a book with lots held
// lots and a pending order or not.
func markStatus(now time.Time, calendars *calendarSet, lots int, pending bool, snapshot *multidaypaper.AccountSnapshot) markState {
	if pending {
		return markUnknown
	}
	if lots == 0 {
		return markZeroFlat
	}
	if snapshot == nil || snapshot.CapturedAt.IsZero() || calendars == nil || now.IsZero() {
		return markUnknown
	}
	session, _, err := calendars.sessionAt(now)
	if err != nil {
		return markUnknown
	}
	if session == "" {
		return markLastSessionMark
	}
	capturedIn, _, err := calendars.sessionAt(snapshot.CapturedAt)
	if err != nil {
		return markUnknown
	}
	age := now.Sub(snapshot.CapturedAt)
	if capturedIn != "" && age >= 0 && age <= markFreshness {
		return markKnown
	}
	return markStale
}

// markForDate is the mark of the book at the end of a requested cycle day:
// on or after the current cycle day it is the mark at now; an earlier day's
// sessions are over, so a held book shows its last session mark.
func markForDate(date, currentDay string, now time.Time, calendars *calendarSet, lots int, pending bool, snapshot *multidaypaper.AccountSnapshot) markState {
	if currentDay == "" || date >= currentDay {
		return markStatus(now, calendars, lots, pending, snapshot)
	}
	switch {
	case pending:
		return markUnknown
	case lots == 0:
		return markZeroFlat
	case snapshot == nil || snapshot.CapturedAt.IsZero():
		return markUnknown
	}
	return markLastSessionMark
}

// markValueKnown reports whether a mark's unrealized value can be shown.
func markValueKnown(state markState) bool {
	return state == markKnown || state == markZeroFlat || state == markLastSessionMark
}
