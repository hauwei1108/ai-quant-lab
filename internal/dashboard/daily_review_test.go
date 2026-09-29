package dashboard

import (
	"encoding/json"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func TestDailyReviewProjectionUsesLatestAppendOnlyCorrection(t *testing.T) {
	day := "2026-09-10"
	subjects := []opsruntime.PortfolioReviewSubject{{Kind: "day_choice", Session: "day", ExchangeTradingDate: "2026-09-09", Result: "cash"}, {Kind: "night_choice", Session: "night", ExchangeTradingDate: day, Result: "cash"}}
	first := opsruntime.DailyResearchReview{SchemaVersion: 2, TradingDate: day, ReviewID: "daily-review-first", Revision: 1, Status: "partial", Subjects: subjects}
	second := opsruntime.DailyResearchReview{SchemaVersion: 2, TradingDate: day, ReviewID: "daily-review-corrected", Revision: 2, Status: "complete", SupersedesReviewID: first.ReviewID, Subjects: subjects}
	makeEvent := func(sequence int64, review opsruntime.DailyResearchReview) runtimeEvent {
		payload, _ := json.Marshal(map[string]any{"review": review})
		return runtimeEvent{sequence: sequence, eventType: "paper.daily_research_review.recorded", payload: string(payload), createdAt: time.Date(2026, 9, 11, 7, 45, 0, 0, taipei)}
	}
	events := []runtimeEvent{makeEvent(1, first), makeEvent(2, second)}
	selected := dailyReviewForDate(events, day)
	latest := latestDailyReview(events)
	if selected == nil || selected.ReviewID != second.ReviewID || latest == nil || latest.ReviewID != second.ReviewID {
		t.Fatalf("latest correction was not projected: selected=%+v latest=%+v", selected, latest)
	}
}
