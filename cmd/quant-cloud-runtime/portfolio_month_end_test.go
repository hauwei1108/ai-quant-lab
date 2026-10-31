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
	} {
		day, _ := time.ParseInLocation(time.DateOnly, tc.day, portfolioTaipei())
		contract, toExpiry, err := turnOfMonthContract(root, day, 4)
		if err != nil || contract != tc.contract || toExpiry != tc.toExpiry {
			t.Fatalf("%s: contract=%s toExpiry=%d err=%v, want %s %d", tc.day, contract, toExpiry, err, tc.contract, tc.toExpiry)
		}
	}
	// December's month end needs the next year's calendar for January's last
	// trading day; without it the entry fails closed instead of guessing.
	day, _ := time.ParseInLocation(time.DateOnly, "2026-12-31", portfolioTaipei())
	if _, _, err := turnOfMonthContract(root, day, 4); err == nil {
		t.Fatal("an unverified next-year expiry was accepted")
	}
}
