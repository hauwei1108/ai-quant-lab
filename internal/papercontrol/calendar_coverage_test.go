package papercontrol

import (
	"testing"
	"time"
)

// Host status carries the loaded calendar's coverage and warns before it runs
// out, because past known_through the Paper path fails closed on its own.
func TestCalendarCoverageWarnsInsideSixtyDaysAndClaimsNothingWithoutAValue(t *testing.T) {
	now := time.Date(2026, 10, 21, 9, 30, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	known, days, warning, ok := calendarCoverage("2026-12-31", now)
	if !ok || known != "2026-12-31" || days != 71 || warning != "" {
		t.Fatalf("far coverage: known=%s days=%d warning=%q ok=%v", known, days, warning, ok)
	}
	known, days, warning, ok = calendarCoverage("2026-12-19", now)
	if !ok || known != "2026-12-19" || days != 59 || warning != "calendar_known_through_within_60_days" {
		t.Fatalf("near coverage: known=%s days=%d warning=%q ok=%v", known, days, warning, ok)
	}
	if _, days, warning, ok = calendarCoverage("2026-10-01", now); !ok || days != -20 || warning == "" {
		t.Fatalf("past coverage must still warn: days=%d warning=%q ok=%v", days, warning, ok)
	}
	for _, value := range []string{"", "2026-13-01", "not-a-date", "2026/12/31"} {
		if _, _, _, ok = calendarCoverage(value, now); ok {
			t.Fatalf("%q must not be reported as coverage", value)
		}
	}
	// A UTC clock on the previous evening is still the same Taipei day.
	utc := time.Date(2026, 10, 20, 23, 0, 0, 0, time.UTC)
	if _, days, _, _ = calendarCoverage("2026-12-31", utc); days != 71 {
		t.Fatalf("Taipei day boundary: days=%d", days)
	}
}
