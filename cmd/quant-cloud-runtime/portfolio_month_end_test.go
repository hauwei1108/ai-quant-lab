package main

import (
	"path/filepath"
	"testing"
	"time"
)

func TestTurnOfMonthContractFollowsTheThirdWednesdayAndTheExchangeCalendar(t *testing.T) {
	root, _ := filepath.Abs("../..")
	for _, tc := range []struct {
		day      string
		contract string
		toExpiry int
	}{
		// Before October's last trading day (2026-10-21) the front month is
		// October itself; the count reaches that day inclusive.
		{"2026-10-16", "TMF202610", 3},
		// Month ends sit after the third Wednesday: the front month is the next
		// delivery month, whose last trading day is far outside a 4-day hold.
		{"2026-10-30", "TMF202611", 13},
		{"2026-11-30", "TMF202612", 12},
		// The last trading day itself already belongs to the next contract
		// (2026-10-23 typhoon closure and 2026-10-26 holiday are skipped).
		{"2026-10-21", "TMF202611", 18},
		// December's month end is already on the January 2027 contract, whose
		// last trading day (2027-01-20) comes from the 2027 calendar.
		{"2026-12-31", "TMF202701", 13},
		// September 2027's third Wednesday (9/15) is the Mid-Autumn closure,
		// so the last trading day moves to 9/16.
		{"2027-09-14", "TMF202709", 1},
		{"2027-09-16", "TMF202710", 22},
	} {
		day, _ := time.ParseInLocation(time.DateOnly, tc.day, portfolioTaipei())
		contract, toExpiry, err := turnOfMonthContract(root, day, 4)
		if err != nil || contract != tc.contract || toExpiry != tc.toExpiry {
			t.Fatalf("%s: contract=%s toExpiry=%d err=%v, want %s %d", tc.day, contract, toExpiry, err, tc.contract, tc.toExpiry)
		}
	}
	// December's month end needs the next year's calendar for January's last
	// trading day; without it (no 2028 calendar yet) the entry fails closed
	// instead of guessing.
	day, _ := time.ParseInLocation(time.DateOnly, "2027-12-30", portfolioTaipei())
	if _, _, err := turnOfMonthContract(root, day, 4); err == nil {
		t.Fatal("an unverified next-year expiry was accepted")
	}
}

// A multi-day lot may not be opened on a front month delivered in the next
// calendar year: the Dec 31 night session is not watched by the host plan, so
// those entries stay refused even though the 2027 calendar resolves the
// contract. The same day's lookup for a day-only lot (D1) still answers.
func TestMultiDayFrontContractRefusesTheUnwatchedYearEndNight(t *testing.T) {
	root, _ := filepath.Abs("../..")
	for _, tc := range []struct {
		day     string
		refused bool
	}{{"2026-12-15", false}, {"2026-12-16", true}, {"2026-12-31", true}, {"2027-01-04", false}} {
		day, _ := time.ParseInLocation(time.DateOnly, tc.day, portfolioTaipei())
		if _, _, err := turnOfMonthContract(root, day, 1); err != nil {
			t.Fatalf("%s: front month lookup failed: %v", tc.day, err)
		}
		if _, _, err := multiDayFrontContract(root, day, 1); (err != nil) != tc.refused {
			t.Fatalf("%s: refused=%v err=%v", tc.day, tc.refused, err)
		}
	}
}
