package main

import (
	"path/filepath"
	"testing"
	"time"
)

// Every exchange-date answer carries the loaded calendar's version and
// coverage so the Host status can warn before the year runs out.
func TestPortfolioExchangeDateReportsCalendarCoverage(t *testing.T) {
	root := filepath.Join("..", "..")
	taipei := time.FixedZone("Asia/Taipei", 8*60*60)
	resolved, err := portfolioExchangeDate(root, "day", time.Date(2026, 10, 21, 10, 0, 0, 0, taipei))
	if err != nil || resolved["status"] != "resolved" || resolved["trading_date"] != "2026-10-21" {
		t.Fatalf("resolved=%v err=%v", resolved, err)
	}
	if resolved["calendar_known_through"] != "2026-12-31" || resolved["calendar_version"] != "2026.2" {
		t.Fatalf("coverage missing from a resolved answer: %v", resolved)
	}
	closed, err := portfolioExchangeDate(root, "day", time.Date(2026, 10, 24, 10, 0, 0, 0, taipei))
	if err != nil || closed["status"] != "closed_session" || closed["calendar_known_through"] != "2026-12-31" {
		t.Fatalf("coverage missing from a closed answer: %v err=%v", closed, err)
	}
}
